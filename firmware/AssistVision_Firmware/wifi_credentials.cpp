#include "wifi_credentials.h"

#include <Preferences.h>
#include <cstdint>
#include <cstring>

namespace wifi_credentials {
namespace {

constexpr char NVS_NAMESPACE[] = "assistvision";
constexpr char RECORD_KEY[] = "sta_wifi";
constexpr uint8_t RECORD_VERSION = 1;

// A single NVS blob keeps the two fields together during an interrupted write.
struct Record {
  uint8_t version;
  Credentials credentials;
};

}  // namespace

bool validate(const char *ssid, const char *password) {
  if (!ssid || !password || !ssid[0] || std::strlen(ssid) > 32) return false;
  const size_t length = std::strlen(password);
  return length == 0 || (length >= 8 && length <= 63) ||
         (length == 64 && std::strspn(password, "0123456789abcdefABCDEF") == length);
}

LoadResult load(Credentials &credentials) {
  credentials = {};
  Preferences preferences;
  // Read-only open avoids creating a namespace on a device that has never connected.
  if (!preferences.begin(NVS_NAMESPACE, true)) return LoadResult::Unavailable;

  const PreferenceType type = preferences.getType(RECORD_KEY);
  if (type == PT_INVALID) return LoadResult::Missing;
  if (type != PT_BLOB || preferences.getBytesLength(RECORD_KEY) != sizeof(Record)) {
    return LoadResult::Invalid;
  }

  Record record = {};
  if (preferences.getBytes(RECORD_KEY, &record, sizeof(record)) != sizeof(record) ||
      record.version != RECORD_VERSION ||
      !std::memchr(record.credentials.ssid, '\0', sizeof(record.credentials.ssid)) ||
      !std::memchr(record.credentials.password, '\0', sizeof(record.credentials.password)) ||
      !validate(record.credentials.ssid, record.credentials.password)) {
    return LoadResult::Invalid;
  }

  credentials = record.credentials;
  return LoadResult::Loaded;
}

bool save(const char *ssid, const char *password) {
  if (!validate(ssid, password)) return false;
  Record record = {};
  record.version = RECORD_VERSION;
  std::memcpy(record.credentials.ssid, ssid, std::strlen(ssid) + 1);
  std::memcpy(record.credentials.password, password, std::strlen(password) + 1);

  Preferences preferences;
  return preferences.begin(NVS_NAMESPACE) &&
         preferences.putBytes(RECORD_KEY, &record, sizeof(record)) == sizeof(record);
}

bool clear() {
  Preferences preferences;
  return preferences.begin(NVS_NAMESPACE) && preferences.remove(RECORD_KEY);
}

}  // namespace wifi_credentials
