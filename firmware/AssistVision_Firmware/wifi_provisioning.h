#pragma once

#include "esp_http_server.h"
#include "wifi_credentials.h"

namespace wifi_provisioning {

bool active();
// Serve setup on the running camera AP until a validated, saved Station connection can take over.
void run(wifi_credentials::ConnectionAttempt attempt);
esp_err_t page(httpd_req_t *request);
esp_err_t submit(httpd_req_t *request);

}  // namespace wifi_provisioning
