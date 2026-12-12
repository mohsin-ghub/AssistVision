#pragma once

#include <cstddef>

struct ifreq;

// Mode changes can also happen in the Station worker or provisioning handler.
class DiscoveryPause {
 public:
  DiscoveryPause();
  ~DiscoveryPause();
  DiscoveryPause(const DiscoveryPause &) = delete;
  DiscoveryPause &operator=(const DiscoveryPause &) = delete;
};

// Call Wi-Fi event notification from Arduino's event task.
void discoveryNetworkChanged();

// These functions run only in the button capture task.
void pollServerDiscovery(const char *token);
const char *discoverUploadUrl(const char *token, char *url, size_t size, ifreq &interface);
bool discoveredNetworkCurrent();
void invalidateDiscoveredServer();
