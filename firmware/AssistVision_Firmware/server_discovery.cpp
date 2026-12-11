#include "server_discovery.h"
#include "discovery_protocol.h"

#include <Arduino.h>
#include <WiFi.h>
#include <atomic>
#include <cstdio>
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
uint32_t observedGeneration = 0;
IPAddress localAddress;
IPAddress netmask;
Endpoint cached;
unsigned long lastProbe = 0;
unsigned long probeInterval = 0;
unsigned long nextBackoff = 1000;
const char *lastFailure = nullptr;

bool configured(const char *token) {
  return std::strlen(token) >= 32 &&
         std::strspn(token, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") == std::strlen(token);
}

bool privateAddress(const uint8_t *address) {
  return address[0] == 10 || (address[0] == 172 && address[1] >= 16 && address[1] <= 31) ||
         (address[0] == 192 && address[1] == 168);
}

bool refreshNetwork() {
  const uint32_t generation = networkGeneration.load();
  const IPAddress address = WiFi.status() == WL_CONNECTED ? WiFi.localIP() : IPAddress();
  const IPAddress mask = address != IPAddress() ? WiFi.subnetMask() : IPAddress();
  if (generation != observedGeneration || address != localAddress || mask != netmask) {
    observedGeneration = generation;
    localAddress = address;
    netmask = mask;
    invalidateDiscoveredServer();
  }
  const uint8_t bytes[] = {address[0], address[1], address[2], address[3]};
  return privateAddress(bytes) && mask != IPAddress();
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

const char *probe(const char *token, Endpoint &endpoint) {
  uint8_t request[REQUEST_BODY_BYTES + MAC_BYTES];
  std::memcpy(request, "AVQ1", 4);
  esp_fill_random(request + 4, NONCE_BYTES);
  uint8_t broadcast[4];
  for (size_t i = 0; i < 4; ++i) {
    request[ADDRESS_OFFSET + i] = localAddress[i];
    broadcast[i] = localAddress[i] | static_cast<uint8_t>(~netmask[i]);
  }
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
      bind(fd, reinterpret_cast<const sockaddr *>(&local), sizeof(local)) != 0 ||
      sendto(fd, request, sizeof(request), MSG_DONTWAIT, reinterpret_cast<const sockaddr *>(&target), sizeof(target))
        != sizeof(request)) {
    close(fd);
    return "discovery broadcast could not be sent";
  }

  const unsigned long started = millis();
  Responses responses;
  while (millis() - started < RESPONSE_WINDOW_MS && networkGeneration.load() == observedGeneration &&
         !responses.ambiguous) {
    uint8_t packet[RESPONSE_BODY_BYTES + MAC_BYTES + 1];
    sockaddr_in remote = {};
    socklen_t addressLength = sizeof(remote);
    const int length = recvfrom(fd, packet, sizeof(packet), MSG_DONTWAIT,
                                reinterpret_cast<sockaddr *>(&remote), &addressLength);
    if (length > 0 && remote.sin_family == AF_INET) {
      uint8_t source[4];
      std::memcpy(source, &remote.sin_addr.s_addr, sizeof(source));
      bool onSubnet = privateAddress(source);
      for (size_t i = 0; i < 4; ++i) onSubnet &= (source[i] & netmask[i]) == (localAddress[i] & netmask[i]);
      if (onSubnet) {
        responses.observe(packet, length, request + 4, source, [&key](const uint8_t *body, size_t bytes, const uint8_t *mac) {
          return psa_mac_verify(key.id, DISCOVERY_MAC, body, bytes, mac, MAC_BYTES) == PSA_SUCCESS;
        });
      }
    }
    delay(5);
  }
  close(fd);
  if (networkGeneration.load() != observedGeneration || WiFi.status() != WL_CONNECTED || WiFi.localIP() != localAddress) {
    return "Wi-Fi changed during discovery";
  }
  if (responses.ambiguous) return "multiple authenticated AssistVision servers answered";
  if (responses.endpoint.port == 0) return "no authenticated AssistVision server answered";
  endpoint = responses.endpoint;
  return nullptr;
}

const char *findServer(const char *token) {
  Endpoint endpoint;
  const char *failure = probe(token, endpoint);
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
  if (configured(token) && refreshNetwork() && millis() - lastProbe >= probeInterval) findServer(token);
}

const char *discoverUploadUrl(const char *token, char *url, size_t size) {
  if (!configured(token)) return "discovery upload token is missing or invalid";
  if (!refreshNetwork()) return "Wi-Fi has no supported private IPv4 connection";
  if (lastFailure && millis() - lastProbe < probeInterval) return lastFailure;
  // Use a new nonce and collect all responses before every JPEG. A cached IP
  // alone cannot authorize an upload after a DHCP reassignment.
  if (const char *failure = findServer(token)) return failure;
  if (networkGeneration.load() != observedGeneration) return "Wi-Fi changed after discovery";
  const int written = std::snprintf(url, size, "http://%u.%u.%u.%u:%u/capture/esp32/upload",
                                    cached.ip[0], cached.ip[1], cached.ip[2], cached.ip[3], cached.port);
  return written >= 0 && static_cast<size_t>(written) < size ? nullptr : "discovered upload URL is too long";
}
