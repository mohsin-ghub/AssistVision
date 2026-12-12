#include "../AssistVision_Firmware/wifi_credentials.h"
#include <Preferences.h>

#include <algorithm>
#include <cassert>

using namespace wifi_credentials;

namespace {
std::vector<std::string> attempts;
std::string availableNetwork;
std::string acceptedPassphrase;

bool tryNetwork(const char *ssid, const char *passphrase) {
  attempts.emplace_back(ssid);
  return availableNetwork == ssid && acceptedPassphrase == passphrase;
}

ConnectionResult connect(const char *ssid, const char *passphrase) {
  availableNetwork = ssid;
  acceptedPassphrase = passphrase;
  return connectAndSave(ssid, passphrase, tryNetwork);
}

void testValidation() {
  const std::string maxSsid(32, 'x');
  const std::string maxPassphrase(63, 'x');
  const std::string rawKey(64, 'a');
  assert(validate(maxSsid.c_str(), maxPassphrase.c_str()));
  assert(validate("test-network", rawKey.c_str()));
  assert(validate("test-network", ""));
  assert(!validate(nullptr, ""));
  assert(!validate("test-network", nullptr));
  assert(!validate("", ""));
  assert(!validate((maxSsid + "x").c_str(), ""));
  assert(!validate("test-network", "short"));
  assert(!validate("test-network", (maxPassphrase + "x").c_str()));
  assert(!validate("test-network", (rawKey + "a").c_str()));
}

void testInitialFallback() {
  const std::string maxSsid(32, 'x');
  const std::string rawKey(64, 'a');
  Networks saved = {};
  assert(!connectAndSave(maxSsid.c_str(), rawKey.c_str(), tryNetwork).connected);
  assert(fake_nvs::namespaces.empty());
  assert(connect(maxSsid.c_str(), rawKey.c_str()).storage == WriteResult::Saved);
  assert(load(saved) == LoadResult::Loaded && saved.count == 1);
  assert(saved.entries[0].ssid == maxSsid && saved.entries[0].password == rawKey);
  assert(load(saved) == LoadResult::Loaded);
  assert(fake_nvs::writes == 1);
  fake_nvs::namespaces.clear();
  fake_nvs::writes = 0;
  attempts.clear();
}

void testStorageAndSelection() {
  Networks saved = {};
  assert(load(saved) == LoadResult::Unavailable);
  assert(fake_nvs::namespaces.empty());
  auto &store = fake_nvs::namespaces["assistvision"];
  store["unrelated"] = {PT_STR, {42}};
  assert(load(saved) == LoadResult::Missing);
  assert(connectAndSave("test-network", "short", tryNetwork).storage == WriteResult::Invalid);
  assert(attempts.empty());

  // Seed the actual Phase 2A format: version followed by fixed NUL-terminated fields.
  std::vector<unsigned char> legacy(1 + 33 + 65);
  legacy[0] = 1;
  std::memcpy(legacy.data() + 1, "test-legacy", sizeof("test-legacy"));
  std::memcpy(legacy.data() + 1 + 33, "fixture-old", sizeof("fixture-old"));
  store["sta_wifi"] = {PT_BLOB, legacy};
  assert(load(saved) == LoadResult::Legacy);
  assert(saved.count == 1 && std::strcmp(saved.entries[0].ssid, "test-legacy") == 0);
  assert(!connectSaved(saved, LoadResult::Legacy, tryNetwork).connected);
  assert(fake_nvs::writes == 0);

  availableNetwork = "test-legacy";
  acceptedPassphrase = "fixture-old";
  fake_nvs::failWrite = true;
  const auto failedMigration = connectSaved(saved, LoadResult::Legacy, tryNetwork);
  assert(failedMigration.connected && failedMigration.storage == WriteResult::StorageError);
  assert(store.at("sta_wifi").bytes == legacy);
  assert(load(saved) == LoadResult::Legacy);
  fake_nvs::failWrite = false;
  assert(connectSaved(saved, LoadResult::Legacy, tryNetwork).storage == WriteResult::Saved);
  assert(load(saved) == LoadResult::Loaded && saved.count == 1);
  assert(std::strcmp(saved.entries[0].password, "fixture-old") == 0);
  assert(connectSaved(saved, LoadResult::Loaded, tryNetwork).storage == WriteResult::Unchanged);
  assert(fake_nvs::writes == 1);

  assert(connect("test-second", "").storage == WriteResult::Saved);
  assert(load(saved) == LoadResult::Loaded && saved.count == 2);
  assert(std::strcmp(saved.entries[0].ssid, "test-second") == 0 && saved.entries[0].password[0] == '\0');
  attempts.clear();
  availableNetwork = "test-legacy";
  acceptedPassphrase = "fixture-old";
  auto selected = connectSaved(saved, LoadResult::Loaded, tryNetwork);
  assert(selected.connected && selected.storage == WriteResult::Saved);
  assert((attempts == std::vector<std::string>{"test-second", "test-legacy"}));
  assert(load(saved) == LoadResult::Loaded && saved.count == 2);
  attempts.clear();
  assert(connectSaved(saved, LoadResult::Loaded, tryNetwork).storage == WriteResult::Unchanged);
  assert(attempts == std::vector<std::string>{"test-legacy"});

  assert(!connectAndSave("test-legacy", "fixture-new", tryNetwork).connected);
  assert(load(saved) == LoadResult::Loaded);
  assert(std::strcmp(saved.entries[0].password, "fixture-old") == 0);
  fake_nvs::failWrite = true;
  const auto failedUpdate = connect("test-legacy", "fixture-new");
  assert(failedUpdate.connected && failedUpdate.storage == WriteResult::StorageError);
  assert(load(saved) == LoadResult::Loaded && saved.count == 2);
  assert(std::strcmp(saved.entries[0].password, "fixture-old") == 0);
  fake_nvs::failWrite = false;
  assert(connect("test-legacy", "fixture-new").storage == WriteResult::Saved);
  assert(connect("test-legacy", "fixture-new").storage == WriteResult::Unchanged);
  assert(load(saved) == LoadResult::Loaded && saved.count == 2);
  assert(std::strcmp(saved.entries[0].password, "fixture-new") == 0);

  for (const char *ssid : {"test-third", "test-fourth", "test-fifth"}) {
    assert(connect(ssid, "").storage == WriteResult::Saved);
  }
  assert(load(saved) == LoadResult::Loaded && saved.count == MAX_NETWORKS);
  const auto fullRecord = store.at("sta_wifi").bytes;
  attempts.clear();
  const auto full = connect("test-sixth", "");
  assert(!full.connected && full.storage == WriteResult::Full);
  assert(attempts.empty() && store.at("sta_wifi").bytes == fullRecord);
  attempts.clear();
  assert(!connectSaved(saved, LoadResult::Loaded, tryNetwork).connected);
  assert((attempts == std::vector<std::string>{"test-fifth", "test-fourth", "test-third", "test-legacy", "test-second"}));
  assert(store.at("sta_wifi").bytes == fullRecord);

  fake_nvs::failWrite = true;
  assert(wifi_credentials::remove("test-fifth") == WriteResult::StorageError);
  assert(store.at("sta_wifi").bytes == fullRecord);
  fake_nvs::failWrite = false;
  assert(wifi_credentials::remove("test-fifth") == WriteResult::Saved);
  assert(wifi_credentials::remove("test-fifth") == WriteResult::NotFound);
  assert(load(saved) == LoadResult::Loaded && saved.count == 4);
  assert(std::strcmp(saved.entries[0].ssid, "test-fourth") == 0);
  assert(connect("test-sixth", "").storage == WriteResult::Saved);
  assert(connect("test-legacy", "fixture-final").storage == WriteResult::Saved);
  assert(load(saved) == LoadResult::Loaded && saved.count == MAX_NETWORKS);
  assert(std::strcmp(saved.entries[0].password, "fixture-final") == 0);
  assert(store.at("unrelated").bytes == std::vector<unsigned char>{42});
}

void testInvalidRecordsAndUnavailableStorage() {
  Networks saved = {};
  auto &record = fake_nvs::namespaces.at("assistvision").at("sta_wifi");
  const auto validRecord = record;
  fake_nvs::failOpen = true;
  assert(load(saved) == LoadResult::Unavailable && saved.count == 0);
  const auto unavailable = connect("test-network", "");
  assert(unavailable.connected && unavailable.storage == WriteResult::StorageError);
  assert(wifi_credentials::remove("test-legacy") == WriteResult::StorageError);
  fake_nvs::failOpen = false;

  fake_nvs::failRead = true;
  assert(load(saved) == LoadResult::Invalid && saved.count == 0);
  assert(saved.entries[0].ssid[0] == '\0' && saved.entries[0].password[0] == '\0');
  assert(wifi_credentials::remove("test-legacy") == WriteResult::Invalid);
  assert(record.bytes == validRecord.bytes);
  fake_nvs::failRead = false;

  record.bytes.pop_back();
  assert(load(saved) == LoadResult::Invalid);
  record = validRecord;
  record.bytes[0] = 99;
  assert(load(saved) == LoadResult::Invalid);
  record = validRecord;
  record.bytes[1] = MAX_NETWORKS + 1;
  assert(load(saved) == LoadResult::Invalid);
  record = validRecord;
  std::fill_n(record.bytes.begin() + 2, sizeof(saved.entries[0].ssid), 'x');
  assert(load(saved) == LoadResult::Invalid);
  record = validRecord;
  std::copy_n(record.bytes.begin() + 2, sizeof(Credentials), record.bytes.begin() + 2 + sizeof(Credentials));
  assert(load(saved) == LoadResult::Invalid && saved.count == 0);
  record = validRecord;
  record.type = PT_STR;
  assert(load(saved) == LoadResult::Invalid);
  const auto invalid = connect("test-network", "");
  assert(invalid.connected && invalid.storage == WriteResult::Invalid);
  assert(record.type == PT_STR);

  record = validRecord;
  while (load(saved) == LoadResult::Loaded && saved.count > 0) {
    assert(wifi_credentials::remove(saved.entries[0].ssid) == WriteResult::Saved);
  }
  assert(saved.count == 0 && load(saved) == LoadResult::Loaded);
}
}  // namespace

int main() {
  testValidation();
  testInitialFallback();
  testStorageAndSelection();
  testInvalidRecordsAndUnavailableStorage();
}
