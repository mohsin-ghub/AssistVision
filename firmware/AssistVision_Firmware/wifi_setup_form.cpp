#include "wifi_setup_form.h"

#include <cstring>

namespace wifi_setup {
namespace {

int hex(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

bool decode(const char *encoded, char *output, size_t capacity) {
  while (*encoded) {
    unsigned char value = *encoded++;
    if (value == '+') value = ' ';
    else if (value == '%') {
      if (!encoded[0] || !encoded[1]) return false;
      const int high = hex(encoded[0]);
      const int low = hex(encoded[1]);
      if (high < 0 || low < 0) return false;
      value = static_cast<unsigned char>((high << 4) | low);
      encoded += 2;
    }
    if (!value || capacity <= 1) return false;
    *output++ = static_cast<char>(value);
    --capacity;
  }
  *output = '\0';
  return true;
}

}  // namespace

bool validApPassword(const char *password) {
  const size_t length = std::strlen(password);
  if (length < 8 || length > 63) return false;
  for (; *password; ++password) {
    if (*password < ' ' || *password > '~') return false;
  }
  return true;
}

bool parseForm(char *body, const char *challenge, Form &form) {
  form = {};
  char action[8] = {};
  char submittedChallenge[33] = {};
  bool hasAction = false, hasChallenge = false, hasSsid = false, hasPassword = false;
  for (char *part = body; part;) {
    char *next = std::strchr(part, '&');
    if (next) *next++ = '\0';
    char *value = std::strchr(part, '=');
    if (!value) return false;
    *value++ = '\0';
    if (!hasAction && std::strcmp(part, "action") == 0) {
      hasAction = decode(value, action, sizeof(action));
      if (!hasAction) return false;
    } else if (!hasChallenge && std::strcmp(part, "challenge") == 0) {
      hasChallenge = decode(value, submittedChallenge, sizeof(submittedChallenge));
      if (!hasChallenge) return false;
    } else if (!hasSsid && std::strcmp(part, "ssid") == 0) {
      hasSsid = decode(value, form.credentials.ssid, sizeof(form.credentials.ssid));
      if (!hasSsid) return false;
    } else if (!hasPassword && std::strcmp(part, "password") == 0) {
      hasPassword = decode(value, form.credentials.password, sizeof(form.credentials.password));
      if (!hasPassword) return false;
    } else {
      return false;
    }
    part = next;
  }
  if (!hasAction || !hasChallenge || std::strcmp(submittedChallenge, challenge) != 0) return false;
  if (std::strcmp(action, "scan") == 0 && !hasSsid && !hasPassword) {
    form.action = Action::Scan;
    return true;
  }
  if (!hasSsid || !form.credentials.ssid[0]) return false;
  if (std::strcmp(action, "remove") == 0 && !hasPassword) {
    form.action = Action::Remove;
    return true;
  }
  if (std::strcmp(action, "connect") == 0 && hasPassword) {
    form.action = Action::Connect;
    return true;
  }
  return false;
}

Outcome submit(const Form &form, wifi_credentials::ConnectionAttempt attempt) {
  using namespace wifi_credentials;
  if (form.action == Action::Remove) {
    const WriteResult removed = wifi_credentials::remove(form.credentials.ssid);
    if (removed == WriteResult::Saved) return {Result::Removed, false};
    if (removed == WriteResult::NotFound) return {Result::NotFound, false};
    return {Result::StorageError, false};
  }
  if (form.action != Action::Connect || !validate(form.credentials.ssid, form.credentials.password)) {
    return {Result::Invalid, false};
  }
  const ConnectionResult result = connectAndSave(form.credentials.ssid, form.credentials.password, attempt);
  if (result.storage == WriteResult::Full) return {Result::Full, result.connected};
  if (!result.connected) return {Result::Failed, false};
  if (result.storage == WriteResult::Saved || result.storage == WriteResult::Unchanged) return {Result::Connected, true};
  return {Result::StorageError, true};
}

}  // namespace wifi_setup
