#include "../AssistVision_Firmware/wifi_setup_form.h"
#include <Preferences.h>

#include <cassert>

namespace {
constexpr char CHALLENGE[] = "0123456789abcdef0123456789abcdef";
unsigned attempts = 0;
bool allowConnection = false;

bool tryNetwork(const char *, const char *) {
  ++attempts;
  return allowConnection;
}

bool parse(const std::string &fields, wifi_setup::Form &form) {
  std::string body = std::string("challenge=") + CHALLENGE + "&" + fields;
  return wifi_setup::parseForm(body.data(), CHALLENGE, form);
}

wifi_setup::Outcome submit(const std::string &fields) {
  wifi_setup::Form form = {};
  assert(parse(fields, form));
  return wifi_setup::submit(form, tryNetwork);
}

void testFormValidation() {
  wifi_setup::Form form = {};
  assert(wifi_setup::validApPassword("ap-sample"));
  assert(wifi_setup::validApPassword(std::string(8, 'a').c_str()));
  assert(wifi_setup::validApPassword(std::string(63, 'a').c_str()));
  assert(!wifi_setup::validApPassword(""));
  assert(!wifi_setup::validApPassword(std::string(7, 'a').c_str()));
  assert(!wifi_setup::validApPassword("fixture-with-line\nbreak"));
  assert(!wifi_setup::validApPassword(std::string(64, 'a').c_str()));
  assert(parse("action=scan", form) && form.action == wifi_setup::Action::Scan);
  assert(parse("action=connect&ssid=Test+%26%2B+%3CWiFi%3E&password=fixture%2Bvalue", form));
  assert(std::strcmp(form.credentials.ssid, "Test &+ <WiFi>") == 0);
  assert(std::strcmp(form.credentials.password, "fixture+value") == 0);
  assert(parse("action=connect&ssid=Test+Open&password=", form));
  assert(parse("action=remove&ssid=+Test++Network+", form));
  assert(std::strcmp(form.credentials.ssid, " Test  Network ") == 0);
  assert(!parse("action=connect&ssid=&password=", form));
  assert(!parse("action=connect&ssid=Test", form));
  assert(!parse("action=connect&ssid=Test&ssid=Other&password=", form));
  assert(!parse("action=remove&ssid=Test&password=", form));
  assert(!parse("action=remove&ssid=Test%00Other", form));
  assert(!parse("action=remove&ssid=Test%1", form));
  assert(!parse("action=remove&ssid=Test%XY", form));
  assert(!parse("action=remove&ssid=" + std::string(33, 'x'), form));
  assert(!parse("action=connect&ssid=Test&password=" + std::string(65, 'x'), form));
  assert(!parse("action=connect&ssid=Test&password=x&challenge=duplicate", form));
  char foreign[] = "action=remove&ssid=Test&challenge=wrong";
  assert(!wifi_setup::parseForm(foreign, CHALLENGE, form));
  assert(submit("action=connect&ssid=Test&password=short").result == wifi_setup::Result::Invalid);
  assert(attempts == 0);
}

void testSetupWorkflow() {
  using wifi_setup::Result;
  assert(submit("action=connect&ssid=Primary&password=fixture-old").result == Result::Failed);
  assert(fake_nvs::namespaces.empty());
  allowConnection = true;
  const auto added = submit("action=connect&ssid=Primary&password=fixture-old");
  assert(added.result == Result::Connected && added.connected);
  auto &record = fake_nvs::namespaces.at("assistvision").at("sta_wifi");
  const auto previous = record.bytes;
  allowConnection = false;
  assert(submit("action=connect&ssid=Primary&password=fixture-incorrect").result == Result::Failed);
  assert(submit("action=connect&ssid=Secondary&password=fixture-new").result == Result::Failed);
  assert(record.bytes == previous);

  allowConnection = true;
  fake_nvs::failWrite = true;
  const auto storageFailure = submit("action=connect&ssid=Primary&password=fixture-new");
  assert(storageFailure.result == Result::StorageError && storageFailure.connected);
  assert(submit("action=remove&ssid=Primary").result == Result::StorageError);
  assert(record.bytes == previous);
  fake_nvs::failWrite = false;
  assert(submit("action=connect&ssid=Primary&password=fixture-new").result == Result::Connected);
  wifi_credentials::Networks saved = {};
  assert(wifi_credentials::load(saved) == wifi_credentials::LoadResult::Loaded && saved.count == 1);
  assert(std::strcmp(saved.entries[0].password, "fixture-new") == 0);

  for (int i = 2; i <= 5; ++i) {
    assert(submit("action=connect&password=&ssid=Network" + std::to_string(i)).result == Result::Connected);
  }
  const auto full = record.bytes;
  const unsigned beforeFull = attempts;
  assert(submit("action=connect&ssid=Network6&password=").result == Result::Full);
  assert(attempts == beforeFull && record.bytes == full);
  assert(submit("action=remove&ssid=Network4").result == Result::Removed);
  assert(submit("action=remove&ssid=Network4").result == Result::NotFound);
  assert(submit("action=connect&ssid=Network6&password=").result == Result::Connected);
  assert(wifi_credentials::load(saved) == wifi_credentials::LoadResult::Loaded && saved.count == 5);
  assert(std::strcmp(saved.entries[0].ssid, "Network6") == 0);
}
}  // namespace

int main() {
  testFormValidation();
  testSetupWorkflow();
}
