#include "../AssistVision_Firmware/wifi_credentials.h"
#include <Preferences.h>

#include <algorithm>
#include <cassert>

using namespace wifi_credentials;

int main() {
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

  Credentials loaded = {};
  assert(load(loaded) == LoadResult::Unavailable);
  assert(fake_nvs::namespaces.empty());
  auto &store = fake_nvs::namespaces["assistvision"];
  store["unrelated"] = {PT_STR, {1}};
  assert(load(loaded) == LoadResult::Missing);
  assert(!save("test-network", "short"));
  assert(fake_nvs::writes == 0);

  assert(save(maxSsid.c_str(), rawKey.c_str()));
  assert(load(loaded) == LoadResult::Loaded);
  assert(loaded.ssid == maxSsid && loaded.password == rawKey);
  assert(load(loaded) == LoadResult::Loaded);
  assert(fake_nvs::writes == 1);

  fake_nvs::failOpen = true;
  assert(load(loaded) == LoadResult::Unavailable);
  assert(!save("test-network", ""));
  assert(!clear());
  fake_nvs::failOpen = false;

  fake_nvs::failWrite = true;
  assert(!save("test-network", ""));
  fake_nvs::failWrite = false;
  assert(load(loaded) == LoadResult::Loaded);
  assert(loaded.ssid == maxSsid && loaded.password == rawKey);

  auto &record = store.at("sta_wifi");
  const auto validRecord = record;
  fake_nvs::failRead = true;
  assert(load(loaded) == LoadResult::Invalid);
  assert(loaded.ssid[0] == '\0' && loaded.password[0] == '\0');
  fake_nvs::failRead = false;

  record.bytes.pop_back();
  assert(load(loaded) == LoadResult::Invalid);
  record = validRecord;
  record.bytes[0] = 0;
  assert(load(loaded) == LoadResult::Invalid);
  record = validRecord;
  std::fill_n(record.bytes.begin() + 1, sizeof(loaded.ssid), 'x');
  assert(load(loaded) == LoadResult::Invalid);
  record = validRecord;
  record.type = PT_STR;
  assert(load(loaded) == LoadResult::Invalid);
  assert(clear());
  assert(load(loaded) == LoadResult::Missing);
  assert(store.count("unrelated") == 1);
  assert(save("test-network", ""));
  assert(load(loaded) == LoadResult::Loaded);
  assert(std::strcmp(loaded.ssid, "test-network") == 0 && loaded.password[0] == '\0');
}
