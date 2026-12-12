#include "wifi_credentials.h"

#include <Preferences.h>
#include <cstdint>
#include <cstring>

namespace wifi_credentials {
namespace {

constexpr char NVS_NAMESPACE[] = "assistvision";
constexpr char RECORD_KEY[] = "sta_wifi";
constexpr uint8_t LEGACY_VERSION = 1;
constexpr uint8_t RECORD_VERSION = 2;

struct LegacyRecord {
  uint8_t version;
  Credentials credentials;
};

// One NVS blob keeps the list and its ordering together during a write.
struct Record {
  uint8_t version;
  Networks networks;
};

bool valid(const Credentials &entry) {
  return std::memchr(entry.ssid, '\0', sizeof(entry.ssid)) &&
         std::memchr(entry.password, '\0', sizeof(entry.password)) &&
         validate(entry.ssid, entry.password);
}

int find(const Networks &networks, const char *ssid) {
  for (uint8_t index = 0; index < networks.count; ++index) {
    if (std::strcmp(networks.entries[index].ssid, ssid) == 0) return index;
  }
  return -1;
}

LoadResult read(Preferences &preferences, Networks &networks) {
  networks = {};
  const PreferenceType type = preferences.getType(RECORD_KEY);
  if (type == PT_INVALID) return LoadResult::Missing;
  if (type != PT_BLOB) return LoadResult::Invalid;

  const size_t size = preferences.getBytesLength(RECORD_KEY);
  if (size == sizeof(LegacyRecord)) {
    LegacyRecord legacy = {};
    if (preferences.getBytes(RECORD_KEY, &legacy, size) != size ||
        legacy.version != LEGACY_VERSION || !valid(legacy.credentials)) return LoadResult::Invalid;
    networks.entries[0] = legacy.credentials;
    networks.count = 1;
    return LoadResult::Legacy;
  }

  Record record = {};
  if (size != sizeof(record) || preferences.getBytes(RECORD_KEY, &record, size) != size ||
      record.version != RECORD_VERSION || record.networks.count > MAX_NETWORKS) return LoadResult::Invalid;

  Networks validated = {};
  for (uint8_t index = 0; index < record.networks.count; ++index) {
    const Credentials &entry = record.networks.entries[index];
    if (!valid(entry) || find(validated, entry.ssid) >= 0) return LoadResult::Invalid;
    validated.entries[validated.count++] = entry;
  }
  networks = validated;
  return LoadResult::Loaded;
}

WriteResult write(Preferences &preferences, const Networks &networks) {
  const Record record = {RECORD_VERSION, networks};
  return preferences.putBytes(RECORD_KEY, &record, sizeof(record)) == sizeof(record)
    ? WriteResult::Saved : WriteResult::StorageError;
}

// Call only after the supplied credentials have established a connection.
WriteResult rememberConnected(const char *ssid, const char *password) {
  Preferences preferences;
  if (!preferences.begin(NVS_NAMESPACE)) return WriteResult::StorageError;

  Networks networks = {};
  const LoadResult source = read(preferences, networks);
  if (source == LoadResult::Invalid) return WriteResult::Invalid;
  int index = find(networks, ssid);
  if (source == LoadResult::Loaded && index == 0 && std::strcmp(networks.entries[0].password, password) == 0) {
    return WriteResult::Unchanged;
  }
  if (index < 0) {
    if (networks.count == MAX_NETWORKS) return WriteResult::Full;
    index = networks.count++;
  }
  for (; index > 0; --index) networks.entries[index] = networks.entries[index - 1];
  Credentials &entry = networks.entries[0];
  entry = {};
  std::memcpy(entry.ssid, ssid, std::strlen(ssid) + 1);
  std::memcpy(entry.password, password, std::strlen(password) + 1);
  return write(preferences, networks);
}

}  // namespace

bool validate(const char *ssid, const char *password) {
  if (!ssid || !password || !ssid[0] || std::strlen(ssid) > 32) return false;
  const size_t length = std::strlen(password);
  return length == 0 || (length >= 8 && length <= 63) ||
         (length == 64 && std::strspn(password, "0123456789abcdefABCDEF") == length);
}

LoadResult load(Networks &networks) {
  networks = {};
  Preferences preferences;
  // Read-only open avoids creating a namespace on a device that has never connected.
  if (!preferences.begin(NVS_NAMESPACE, true)) return LoadResult::Unavailable;
  return read(preferences, networks);
}

ConnectionResult connectSaved(const Networks &networks, LoadResult source, ConnectionAttempt attempt) {
  for (uint8_t index = 0; index < networks.count; ++index) {
    const Credentials &entry = networks.entries[index];
    if (!attempt(entry.ssid, entry.password)) continue;
    const WriteResult storage = index == 0 && source == LoadResult::Loaded
      ? WriteResult::Unchanged : rememberConnected(entry.ssid, entry.password);
    return {true, storage};
  }
  return {false, WriteResult::Unchanged};
}

ConnectionResult connectAndSave(const char *ssid, const char *password, ConnectionAttempt attempt) {
  if (!validate(ssid, password)) return {false, WriteResult::Invalid};
  Networks networks = {};
  load(networks);
  if (networks.count == MAX_NETWORKS && find(networks, ssid) < 0) return {false, WriteResult::Full};
  if (!attempt(ssid, password)) return {false, WriteResult::Unchanged};
  return {true, rememberConnected(ssid, password)};
}

WriteResult remove(const char *ssid) {
  if (!ssid || !ssid[0] || std::strlen(ssid) > 32) return WriteResult::Invalid;
  Preferences preferences;
  if (!preferences.begin(NVS_NAMESPACE)) return WriteResult::StorageError;

  Networks networks = {};
  if (read(preferences, networks) == LoadResult::Invalid) return WriteResult::Invalid;
  const int index = find(networks, ssid);
  if (index < 0) return WriteResult::NotFound;
  --networks.count;
  for (int next = index; next < networks.count; ++next) networks.entries[next] = networks.entries[next + 1];
  networks.entries[networks.count] = {};
  return write(preferences, networks);
}

}  // namespace wifi_credentials
