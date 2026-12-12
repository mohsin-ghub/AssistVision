#include "../AssistVision_Firmware/discovery_protocol.h"

#include <cassert>

using namespace assistvision_discovery;

static void testNetworkSelection() {
  assert(selectInterface(true, false, true) == Interface::Station);
  assert(selectInterface(false, true, true) == Interface::AccessPoint);
  assert(selectInterface(true, true, true) == Interface::None);
  assert(selectInterface(true, false, false) == Interface::None);
  assert(selectInterface(false, true, false) == Interface::None);
  assert(selectInterface(false, false, true) == Interface::None);

  const Network ap{4, Interface::AccessPoint, {192, 168, 4, 1}, {255, 255, 255, 0}};
  const Network station{4, Interface::Station, {10, 0, 10, 20}, {255, 255, 254, 0}};
  const uint8_t laptop[] = {192, 168, 4, 37};
  const uint8_t differentSubnet[] = {192, 168, 5, 37};
  const uint8_t stationHost[] = {10, 0, 11, 9};
  const uint8_t apBroadcast[] = {192, 168, 4, 255};
  const uint8_t stationBroadcast[] = {10, 0, 11, 255};
  uint8_t actual[4];
  ap.broadcast(actual);
  assert(std::memcmp(actual, apBroadcast, sizeof(actual)) == 0);
  station.broadcast(actual);
  assert(std::memcmp(actual, stationBroadcast, sizeof(actual)) == 0);
  assert(ap.contains(laptop) && !ap.contains(differentSubnet) && !ap.contains(stationHost));
  assert(station.contains(stationHost) && !station.contains(laptop));

  Network changed = ap;
  assert(changed == ap);
  ++changed.generation;  // A disconnect or mode round trip can retain the same IPv4 address.
  assert(!(changed == ap));
  changed = ap;
  changed.interface = Interface::Station;
  assert(!(changed == ap));
  changed = ap;
  changed.address[3] = 2;
  assert(!(changed == ap));
  changed = ap;
  changed.netmask[2] = 254;
  assert(!(changed == ap));
}

int main() {
  testNetworkSelection();
  const uint8_t nonce[NONCE_BYTES] = {1, 2, 3};
  const uint8_t replayNonce[NONCE_BYTES] = {4, 5, 6};
  const uint8_t wifi[] = {192, 168, 10, 5};
  const uint8_t lan[] = {192, 168, 10, 6};
  uint8_t packet[RESPONSE_BODY_BYTES + MAC_BYTES] = {};
  std::memcpy(packet, "AVR1", 4);
  std::memcpy(packet + 4, nonce, sizeof(nonce));
  std::memcpy(packet + ADDRESS_OFFSET, wifi, sizeof(wifi));
  packet[REQUEST_BODY_BYTES] = 0x13;
  packet[REQUEST_BODY_BYTES + 1] = 0xD9;

  // This fixture isolates the response parser and candidate selection. The
  // actual signature is checked separately in discovery transport tests.
  const auto verified = [](const uint8_t *, size_t length, const uint8_t *tag) {
    return length == RESPONSE_BODY_BYTES && tag[0] == 1;
  };
  Responses responses;
  responses.observe(packet, sizeof(packet), nonce, wifi, verified);
  assert(responses.endpoint.port == 0);
  packet[RESPONSE_BODY_BYTES] = 1;
  responses.observe(packet, sizeof(packet) - 1, nonce, wifi, verified);
  responses.observe(packet, sizeof(packet), replayNonce, wifi, verified);
  responses.observe(packet, sizeof(packet), nonce, lan, verified);
  packet[0] = 'X';
  responses.observe(packet, sizeof(packet), nonce, wifi, verified);
  assert(responses.endpoint.port == 0);
  packet[0] = 'A';
  responses.observe(packet, sizeof(packet), nonce, wifi, verified);
  responses.observe(packet, sizeof(packet), nonce, wifi, verified);
  assert(responses.endpoint.port == 5081 && !responses.ambiguous);
  packet[REQUEST_BODY_BYTES + 1] = 0xDA;
  responses.observe(packet, sizeof(packet), nonce, wifi, verified);
  assert(responses.ambiguous);

  Responses differentHosts;
  differentHosts.observe(packet, sizeof(packet), nonce, wifi, verified);
  std::memcpy(packet + ADDRESS_OFFSET, lan, sizeof(lan));
  differentHosts.observe(packet, sizeof(packet), nonce, lan, verified);
  assert(differentHosts.ambiguous);
}
