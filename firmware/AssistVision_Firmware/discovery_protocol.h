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
