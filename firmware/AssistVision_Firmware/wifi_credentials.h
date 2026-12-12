#pragma once

#include <cstdint>

namespace wifi_credentials {

constexpr uint8_t MAX_NETWORKS = 5;

struct Credentials {
  char ssid[33];
  char password[65];
};

struct Networks {
  uint8_t count;
  Credentials entries[MAX_NETWORKS];  // Most recently connected first.
};

enum class LoadResult { Loaded, Legacy, Missing, Invalid, Unavailable };
enum class WriteResult { Saved, Unchanged, Full, Invalid, NotFound, StorageError };

struct ConnectionResult {
  bool connected;
  WriteResult storage;
};

// Must confirm a fresh connection and IP for the supplied credentials before returning true.
using ConnectionAttempt = bool (*)(const char *ssid, const char *password);

// Both arguments must be NUL-terminated strings. An empty password denotes an open network.
bool validate(const char *ssid, const char *password);
LoadResult load(Networks &networks);
ConnectionResult connectSaved(const Networks &networks, LoadResult source, ConnectionAttempt attempt);
ConnectionResult connectAndSave(const char *ssid, const char *password, ConnectionAttempt attempt);
WriteResult remove(const char *ssid);

}  // namespace wifi_credentials
