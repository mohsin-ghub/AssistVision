#pragma once

#include "wifi_credentials.h"

namespace wifi_setup {

enum class Action { Scan, Connect, Remove };
enum class Result { Invalid, Failed, Full, StorageError, Connected, Removed, NotFound };

struct Form {
  Action action;
  wifi_credentials::Credentials credentials;
};

struct Outcome {
  Result result;
  bool connected;
};

bool validApPassword(const char *password);
bool parseForm(char *body, const char *challenge, Form &form);
Outcome submit(const Form &form, wifi_credentials::ConnectionAttempt attempt);

}  // namespace wifi_setup
