#pragma once

namespace wifi_credentials {

struct Credentials {
  char ssid[33];
  char password[65];
};

enum class LoadResult { Loaded, Missing, Invalid, Unavailable };

// Both arguments must be NUL-terminated strings. An empty password denotes an open network.
bool validate(const char *ssid, const char *password);
LoadResult load(Credentials &credentials);
bool save(const char *ssid, const char *password);
// Returns true when the Station credential record is removed.
bool clear();

}  // namespace wifi_credentials
