#pragma once

#include <cstddef>

// Call Wi-Fi event notification from Arduino's event task. The remaining
// functions run only in the button capture task.
void discoveryNetworkChanged();
void pollServerDiscovery(const char *token);
const char *discoverUploadUrl(const char *token, char *url, size_t size);
void invalidateDiscoveredServer();
