#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace assistvision_discovery {
constexpr uint16_t DISCOVERY_PORT = 45831;
constexpr size_t NONCE_BYTES = 16;
constexpr size_t MAC_BYTES = 32;
constexpr size_t ADDRESS_OFFSET = 4 + NONCE_BYTES;
constexpr size_t REQUEST_BODY_BYTES = ADDRESS_OFFSET + 4;
constexpr size_t RESPONSE_BODY_BYTES = REQUEST_BODY_BYTES + 2;

enum class Interface : uint8_t { None, Station, AccessPoint };

constexpr Interface selectInterface(bool stationEnabled, bool apEnabled, bool ready) {
  if (!ready || stationEnabled == apEnabled) return Interface::None;
  return stationEnabled ? Interface::Station : Interface::AccessPoint;
}

inline bool privateAddress(const uint8_t *address) {
  return address[0] == 10 || (address[0] == 172 && address[1] >= 16 && address[1] <= 31) ||
         (address[0] == 192 && address[1] == 168);
}

struct Network {
  uint32_t generation = 0;
  Interface interface = Interface::None;
  uint8_t address[4] = {};
  uint8_t netmask[4] = {};

  bool operator==(const Network &other) const {
    return generation == other.generation && interface == other.interface &&
           std::memcmp(address, other.address, sizeof(address)) == 0 &&
           std::memcmp(netmask, other.netmask, sizeof(netmask)) == 0;
  }

  void broadcast(uint8_t *destination) const {
    for (size_t i = 0; i < sizeof(address); ++i) destination[i] = address[i] | static_cast<uint8_t>(~netmask[i]);
  }

  bool contains(const uint8_t *peer) const {
    if (!privateAddress(peer)) return false;
    for (size_t i = 0; i < sizeof(address); ++i) {
      if ((peer[i] & netmask[i]) != (address[i] & netmask[i])) return false;
    }
    return true;
  }
};

struct Endpoint {
  uint8_t ip[4] = {};
  uint16_t port = 0;

  bool operator==(const Endpoint &other) const {
    return port == other.port && std::memcmp(ip, other.ip, sizeof(ip)) == 0;
  }
};

struct Responses {
  Endpoint endpoint;
  bool ambiguous = false;

  template<typename Verify>
  void observe(const uint8_t *packet, size_t length, const uint8_t *nonce, const uint8_t *source, Verify verify) {
    if (length != RESPONSE_BODY_BYTES + MAC_BYTES || std::memcmp(packet, "AVR1", 4) != 0 ||
        std::memcmp(packet + 4, nonce, NONCE_BYTES) != 0 ||
        std::memcmp(packet + ADDRESS_OFFSET, source, 4) != 0 ||
        !verify(packet, RESPONSE_BODY_BYTES, packet + RESPONSE_BODY_BYTES)) {
      return;
    }
    Endpoint candidate;
    std::memcpy(candidate.ip, source, sizeof(candidate.ip));
    candidate.port = (static_cast<uint16_t>(packet[REQUEST_BODY_BYTES]) << 8) | packet[REQUEST_BODY_BYTES + 1];
    if (candidate.port != 0) {
      if (endpoint.port == 0) endpoint = candidate;
      else if (!(endpoint == candidate)) ambiguous = true;
    }
  }
};
}  // namespace assistvision_discovery
