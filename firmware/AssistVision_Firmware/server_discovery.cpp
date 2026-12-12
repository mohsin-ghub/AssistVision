#include "server_discovery.h"
#include "discovery_protocol.h"

#include <Arduino.h>
#include <WiFi.h>
#include <atomic>
#include <cstdio>
#include "esp_netif.h"
#include "esp_random.h"
#include "lwip/sockets.h"
#include "psa/crypto.h"

namespace {
using namespace assistvision_discovery;
constexpr unsigned long RESPONSE_WINDOW_MS = 400;
constexpr unsigned long HEALTHY_CHECK_MS = 30000;
constexpr unsigned long MAX_BACKOFF_MS = 16000;
constexpr psa_algorithm_t DISCOVERY_MAC = PSA_ALG_HMAC(PSA_ALG_SHA_256);

std::atomic<uint32_t> networkGeneration{0};
std::atomic<unsigned> networkPauses{0};
assistvision_discovery::Network observed;
Endpoint cached;
unsigned long lastProbe = 0;
unsigned long probeInterval = 0;
unsigned long nextBackoff = 1000;
const char *lastFailure = nullptr;

bool configured(const char *token) {
  return std::strlen(token) >= 32 &&
         std::strspn(token, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") == std::strlen(token);
}

assistvision_discovery::Network currentNetwork() {
  if (networkPauses.load()) return {};
  assistvision_discovery::Network network;
  network.generation = networkGeneration.load();
  const wifi_mode_t mode = WiFi.getMode();
  const bool station = (mode & WIFI_MODE_STA) != 0;
  const bool ap = (mode & WIFI_MODE_AP) != 0;
  const bool ready = (mode == WIFI_STA && WiFi.status() == WL_CONNECTED) ||
                     (mode == WIFI_AP && WiFi.AP.started());
  network.interface = selectInterface(station, ap, ready);
  if (network.interface == Interface::None) return {};

  NetworkInterface &interface = station ? static_cast<NetworkInterface &>(WiFi.STA) : WiFi.AP;
  const IPAddress ip = interface.localIP();
  const IPAddress mask = interface.subnetMask();
  for (size_t i = 0; i < sizeof(network.address); ++i) {
    network.address[i] = ip[i];
    network.netmask[i] = mask[i];
  }
  if (!privateAddress(network.address) || mask == IPAddress() || networkPauses.load() ||
      networkGeneration.load() != network.generation || WiFi.getMode() != mode) return {};
  return network;
}

bool refreshNetwork() {
  const auto network = currentNetwork();
  if (!(network == observed)) {
    observed = network;
    invalidateDiscoveredServer();
  }
  return network.interface != Interface::None;
}

bool getInterfaceName(ifreq &name) {
  if (!discoveredNetworkCurrent()) return false;
  auto *netif = observed.interface == Interface::Station ? WiFi.STA.netif() : WiFi.AP.netif();
  return netif && esp_netif_get_netif_impl_name(netif, name.ifr_name) == ESP_OK &&
         discoveredNetworkCurrent();
}

struct DiscoveryKey {
  mbedtls_svc_key_id_t id = {};
  bool imported = false;

  explicit DiscoveryKey(const char *token) {
    static const bool initialized = psa_crypto_init() == PSA_SUCCESS;
    if (!initialized) return;
    psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attributes, PSA_KEY_TYPE_HMAC);
    psa_set_key_usage_flags(&attributes, PSA_KEY_USAGE_SIGN_MESSAGE | PSA_KEY_USAGE_VERIFY_MESSAGE);
    psa_set_key_algorithm(&attributes, DISCOVERY_MAC);
    imported = psa_import_key(&attributes, reinterpret_cast<const uint8_t *>(token), std::strlen(token), &id) == PSA_SUCCESS;
  }

  ~DiscoveryKey() {
    if (imported) psa_destroy_key(id);
  }
};

sockaddr_in udpAddress(const uint8_t *address, uint16_t port) {
  sockaddr_in result = {};
  result.sin_family = AF_INET;
  result.sin_port = htons(port);
  std::memcpy(&result.sin_addr.s_addr, address, 4);
  return result;
}

const char *probe(const char *token, Endpoint &endpoint, const ifreq &interface) {
  uint8_t request[REQUEST_BODY_BYTES + MAC_BYTES];
  std::memcpy(request, "AVQ1", 4);
  esp_fill_random(request + 4, NONCE_BYTES);
  uint8_t broadcast[4];
  std::memcpy(request + ADDRESS_OFFSET, observed.address, sizeof(observed.address));
  observed.broadcast(broadcast);
  DiscoveryKey key(token);
  size_t macSize = 0;
  if (!key.imported || psa_mac_compute(key.id, DISCOVERY_MAC, request, REQUEST_BODY_BYTES,
                                       request + REQUEST_BODY_BYTES, MAC_BYTES, &macSize) != PSA_SUCCESS || macSize != MAC_BYTES) {
    return "discovery could not authenticate its request";
  }

  const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  if (fd < 0) return "discovery could not open its UDP socket";
  const int enable = 1;
  const auto local = udpAddress(request + ADDRESS_OFFSET, 0);
  const auto target = udpAddress(broadcast, DISCOVERY_PORT);
  if (setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &enable, sizeof(enable)) != 0 ||
      setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, &interface, sizeof(interface)) != 0 ||
      bind(fd, reinterpret_cast<const sockaddr *>(&local), sizeof(local)) != 0 ||
      !discoveredNetworkCurrent() ||
      sendto(fd, request, sizeof(request), MSG_DONTWAIT, reinterpret_cast<const sockaddr *>(&target), sizeof(target))
        != sizeof(request)) {
    close(fd);
    return "discovery broadcast could not be sent";
  }

  const unsigned long started = millis();
  Responses responses;
  while (millis() - started < RESPONSE_WINDOW_MS && networkGeneration.load() == observed.generation &&
         !responses.ambiguous) {
    uint8_t packet[RESPONSE_BODY_BYTES + MAC_BYTES + 1];
    sockaddr_in remote = {};
    socklen_t addressLength = sizeof(remote);
    const int length = recvfrom(fd, packet, sizeof(packet), MSG_DONTWAIT,
                                reinterpret_cast<sockaddr *>(&remote), &addressLength);
    if (length > 0 && remote.sin_family == AF_INET) {
      uint8_t source[4];
      std::memcpy(source, &remote.sin_addr.s_addr, sizeof(source));
      if (observed.contains(source)) {
        responses.observe(packet, length, request + 4, source, [&key](const uint8_t *body, size_t bytes, const uint8_t *mac) {
          return psa_mac_verify(key.id, DISCOVERY_MAC, body, bytes, mac, MAC_BYTES) == PSA_SUCCESS;
        });
      }
    }
    delay(5);
  }
  close(fd);
  if (!discoveredNetworkCurrent()) {
    return "Wi-Fi changed during discovery";
  }
  if (responses.ambiguous) return "multiple authenticated AssistVision servers answered";
  if (responses.endpoint.port == 0) return "no authenticated AssistVision server answered";
  endpoint = responses.endpoint;
  return nullptr;
}

const char *findServer(const char *token, ifreq &interface) {
  Endpoint endpoint;
  const char *failure = getInterfaceName(interface) ? probe(token, endpoint, interface) : "Wi-Fi interface changed before discovery";
  lastProbe = millis();
  if (failure) {
    if (lastFailure != failure) Serial.printf("Server discovery: %s\n", failure);
    cached = {};
    probeInterval = nextBackoff;
    nextBackoff = min(MAX_BACKOFF_MS, nextBackoff * 2);
  } else {
    if (!(cached == endpoint)) Serial.println("Server discovery: authenticated AssistVision server found");
    cached = endpoint;
    probeInterval = HEALTHY_CHECK_MS;
    nextBackoff = 1000;
  }
  lastFailure = failure;
  return failure;
}
}  // namespace

DiscoveryPause::DiscoveryPause() {
  networkPauses.fetch_add(1);
  discoveryNetworkChanged();
}

DiscoveryPause::~DiscoveryPause() {
  discoveryNetworkChanged();
  networkPauses.fetch_sub(1);
}

void discoveryNetworkChanged() {
  networkGeneration.fetch_add(1);
}

void invalidateDiscoveredServer() {
  cached = {};
  probeInterval = 0;
  nextBackoff = 1000;
  lastFailure = nullptr;
}

void pollServerDiscovery(const char *token) {
  if (configured(token) && refreshNetwork() && millis() - lastProbe >= probeInterval) {
    ifreq interface = {};
    findServer(token, interface);
  }
}

bool discoveredNetworkCurrent() {
  return observed.interface != Interface::None && currentNetwork() == observed;
}

const char *discoverUploadUrl(const char *token, char *url, size_t size, ifreq &interface) {
  if (!configured(token)) return "discovery upload token is missing or invalid";
  if (!refreshNetwork()) return "Wi-Fi has no supported private IPv4 connection";
  if (lastFailure && millis() - lastProbe < probeInterval) return lastFailure;
  // Use a new nonce and collect all responses before every JPEG. A cached IP
  // alone cannot authorize an upload after a DHCP reassignment.
  if (const char *failure = findServer(token, interface)) return failure;
  if (!discoveredNetworkCurrent()) return "Wi-Fi changed after discovery";
  const int written = std::snprintf(url, size, "http://%u.%u.%u.%u:%u/capture/esp32/upload",
                                    cached.ip[0], cached.ip[1], cached.ip[2], cached.ip[3], cached.port);
  return written >= 0 && static_cast<size_t>(written) < size ? nullptr : "discovered upload URL is too long";
}
