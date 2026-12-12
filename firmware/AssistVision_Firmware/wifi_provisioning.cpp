#include <Arduino.h>
#include <WiFi.h>
#include "wifi_provisioning.h"
#include "wifi_setup_form.h"
#include "server_discovery.h"
#include <atomic>
#include <cstring>
#include "esp_random.h"
#include "esp_wifi.h"
#include "esp_wifi_ap_get_sta_list.h"
#include "lwip/sockets.h"

namespace wifi_provisioning {
namespace {

enum class State { Inactive, Ready, Busy, Complete };
std::atomic<State> state{State::Inactive};
wifi_credentials::ConnectionAttempt connectStation = nullptr;
const char *setupNotice = nullptr;
char challenge[33];

uint32_t ipv4(const sockaddr_storage &address) {
  if (address.ss_family == AF_INET) {
    return reinterpret_cast<const sockaddr_in &>(address).sin_addr.s_addr;
  }
  if (address.ss_family == AF_INET6) {
    const in6_addr &ip = reinterpret_cast<const sockaddr_in6 &>(address).sin6_addr;
    if (IN6_IS_ADDR_V4MAPPED(&ip)) {
      uint32_t mapped;
      std::memcpy(&mapped, ip.s6_addr + 12, sizeof(mapped));
      return mapped;
    }
  }
  return 0;
}

bool onCameraAp(httpd_req_t *request) {
  if (!active()) return false;
  const auto apIp = static_cast<uint32_t>(WiFi.softAPIP());
  const int socket = httpd_req_to_sockfd(request);
  sockaddr_storage local = {}, peer = {};
  socklen_t localSize = sizeof(local), peerSize = sizeof(peer);
  if (!apIp || getsockname(socket, reinterpret_cast<sockaddr *>(&local), &localSize) != 0 ||
      ipv4(local) != apIp ||
      getpeername(socket, reinterpret_cast<sockaddr *>(&peer), &peerSize) != 0) return false;
  const uint32_t peerIp = ipv4(peer);
  if (!peerIp) return false;

  wifi_sta_list_t stations = {};
  wifi_sta_mac_ip_list_t leases = {};
  if (esp_wifi_ap_get_sta_list(&stations) != ESP_OK ||
      esp_wifi_ap_get_sta_list_with_ip(&stations, &leases) != ESP_OK) return false;
  for (int i = 0; i < leases.num; ++i) {
    if (leases.sta[i].ip.addr == peerIp) return true;
  }
  return false;
}

bool validHost(httpd_req_t *request) {
  char host[24];
  return httpd_req_get_hdr_value_str(request, "Host", host, sizeof(host)) == ESP_OK &&
    (std::strcmp(host, "192.168.4.1") == 0 || std::strcmp(host, "192.168.4.1:80") == 0);
}

struct Page {
  httpd_req_t *request;
  esp_err_t error = ESP_OK;

  void append(const char *text) {
    if (error == ESP_OK) error = httpd_resp_sendstr_chunk(request, text);
  }

  void ssid(const char *text) {
    // One SSID is at most 32 bytes. A single chunk avoids many tiny TCP writes.
    char escaped[32 * 6 + 1];
    char *out = escaped;
    for (size_t i = 0; i < 32 && text[i]; ++i) {
      const char *entity = nullptr;
      switch (text[i]) {
        case '&': entity = "&amp;"; break;
        case '<': entity = "&lt;"; break;
        case '>': entity = "&gt;"; break;
        case '"': entity = "&quot;"; break;
        case '\'': entity = "&#39;"; break;
        default: *out++ = text[i]; break;
      }
      if (entity) {
        const size_t length = std::strlen(entity);
        std::memcpy(out, entity, length);
        out += length;
      }
    }
    *out = '\0';
    append(escaped);
  }

  void startForm() {
    append("<form method=post action=/wifi/setup autocomplete=off><input type=hidden name=challenge value=\"");
    append(challenge);
    append("\">");
  }
};

bool compatible(wifi_auth_mode_t security) {
  return security == WIFI_AUTH_OPEN || security == WIFI_AUTH_WPA2_PSK || security == WIFI_AUTH_WPA_WPA2_PSK ||
         security == WIFI_AUTH_WPA3_PSK || security == WIFI_AUTH_WPA2_WPA3_PSK;
}

esp_err_t render(httpd_req_t *request, const char *message, int16_t scanned = 0, bool done = false) {
  httpd_resp_set_type(request, "text/html; charset=utf-8");
  httpd_resp_set_hdr(request, "Cache-Control", "no-store");
  httpd_resp_set_hdr(request, "Content-Security-Policy", "default-src 'none'; form-action 'self'; frame-ancestors 'none'");
  Page page{request};
  page.append("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\">"
              "<title>AssistVision Wi-Fi setup</title><main><p><a href=\"/\">Camera</a></p><h1>AssistVision Wi-Fi setup</h1>");
  if (message) {
    page.append("<p role=status>");
    page.append(message);
    page.append("</p>");
  }
  if (!done) {
    page.startForm();
    page.append("<button name=action value=scan>Scan for Wi-Fi networks</button></form>");
    page.startForm();
    page.append("<p><label>Network name (SSID) <input name=ssid list=networks maxlength=32 required></label></p>"
                "<datalist id=networks>");
    for (int i = 0, shown = 0; i < scanned && shown < 25; ++i) {
      const String name = WiFi.SSID(i);
      if (!name.length() || !compatible(WiFi.encryptionType(i))) continue;
      page.append("<option value=\"");
      page.ssid(name.c_str());
      page.append("\"></option>");
      ++shown;
    }
    page.append("</datalist><p><label>Network password <input type=password name=password maxlength=64 "
                "autocomplete=new-password></label></p><p>Leave the password blank only for an open network.</p>"
                "<button name=action value=connect>Connect and save</button></form>");
    wifi_credentials::Networks saved = {};
    wifi_credentials::load(saved);
    if (saved.count) {
      page.append("<h2>Saved networks</h2>");
      if (saved.count == wifi_credentials::MAX_NETWORKS) {
        page.append("<p>All five slots are in use. To add another network, select a saved network to remove.</p>");
      }
      page.startForm();
      page.append("<label>Network to remove <select name=ssid required><option value=\"\">Choose a network</option>");
      for (uint8_t i = 0; i < saved.count; ++i) {
        page.append("<option value=\"");
        page.ssid(saved.entries[i].ssid);
        page.append("\">");
        page.ssid(saved.entries[i].ssid);
        page.append("</option>");
      }
      page.append("</select></label> <button name=action value=remove>Remove selected network</button></form>");
    }
  }
  page.append("</main></html>");
  if (page.error != ESP_OK) return page.error;
  return httpd_resp_send_chunk(request, nullptr, 0);
}

esp_err_t showOutcome(httpd_req_t *request, const char *message) {
  // AP+Station channel changes can interrupt the browser's original request.
  setupNotice = message;
  return render(request, message);
}

bool connectFromCameraAp(const char *ssid, const char *password) {
  return WiFi.mode(WIFI_AP_STA) && connectStation(ssid, password);
}

void restoreCameraAp() {
  if (WiFi.getMode() != WIFI_AP && !WiFi.mode(WIFI_AP)) {
    WiFi.disconnect(false, false, 500);
    Serial.println("Wi-Fi setup: could not restore AP-only mode.");
  }
}

esp_err_t handleForm(httpd_req_t *request) {
  const size_t length = request->content_len;
  char body[400];
  char type[64];
  constexpr char FORM_TYPE[] = "application/x-www-form-urlencoded";
  if (httpd_req_get_hdr_value_str(request, "Content-Type", type, sizeof(type)) != ESP_OK ||
      std::strncmp(type, FORM_TYPE, sizeof(FORM_TYPE) - 1) != 0 ||
      (type[sizeof(FORM_TYPE) - 1] && type[sizeof(FORM_TYPE) - 1] != ';') ||
      length == 0 || length >= sizeof(body)) {
    return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Invalid setup submission.");
  }
  size_t received = 0;
  const unsigned long started = millis();
  while (received < length) {
    if (millis() - started >= 5000) return ESP_FAIL;
    const int size = httpd_req_recv(request, body + received, length - received);
    if (size <= 0) return ESP_FAIL;
    received += size;
  }
  body[length] = '\0';
  wifi_setup::Form form = {};
  if (std::memchr(body, '\0', length) || !wifi_setup::parseForm(body, challenge, form)) {
    return render(request, "Invalid setup submission. Enter the network details and try again.");
  }
  const DiscoveryPause pause;
  if (form.action == wifi_setup::Action::Scan) {
    const int16_t found = WiFi.scanNetworks(false, false, false, 120);
    const auto response = render(request, found < 0 ? "Scan failed. Enter the network name manually or try again." :
      "Choose a network from the suggestions or enter its name manually.", found);
    WiFi.scanDelete();
    restoreCameraAp();
    return response;
  }

  using wifi_setup::Result;
  const auto outcome = wifi_setup::submit(form, connectFromCameraAp);
  if (outcome.result != Result::Connected) restoreCameraAp();
  switch (outcome.result) {
    case Result::Connected: {
      const auto response = render(request, "Connected and saved. Rejoin your Wi-Fi network. The camera is switching to Station mode.", 0, true);
      state.store(State::Complete);
      return response;
    }
    case Result::Failed:
      return showOutcome(request, "Could not connect to that network. Check the network name, password, and signal, then try again.");
    case Result::Full:
      return showOutcome(request, "All five slots are in use. Remove a saved network before adding another.");
    case Result::StorageError:
      return showOutcome(request, "Could not update saved networks. Setup is still open.");
    case Result::Removed:
      return showOutcome(request, "The selected network was removed.");
    case Result::NotFound:
      return showOutcome(request, "That network is no longer saved.");
    case Result::Invalid:
      return showOutcome(request, "Enter a valid network name and Wi-Fi password, or leave the password blank for an open network.");
  }
  return ESP_FAIL;
}

}  // namespace

bool active() {
  return state.load() != State::Inactive;
}

void run(wifi_credentials::ConnectionAttempt attempt) {
  uint8_t random[16];
  esp_fill_random(random, sizeof(random));
  constexpr char hexDigits[] = "0123456789abcdef";
  for (size_t i = 0; i < sizeof(random); ++i) {
    challenge[i * 2] = hexDigits[random[i] >> 4];
    challenge[i * 2 + 1] = hexDigits[random[i] & 15];
  }
  challenge[32] = '\0';
  connectStation = attempt;
  setupNotice = nullptr;
  state.store(State::Ready);
  Serial.println("Wi-Fi setup: join AssistVision_CAM and open http://192.168.4.1/wifi/setup.");
  for (;;) {
    if (state.load() == State::Complete) {
      delay(1500);  // Give the browser time to receive the confirmation.
      const DiscoveryPause pause;
      if (WiFi.status() == WL_CONNECTED && WiFi.mode(WIFI_STA)) {
        state.store(State::Inactive);
        return;
      }
      restoreCameraAp();
      setupNotice = "Network saved, but the Station connection did not stay active. The camera AP remains available.";
      state.store(State::Ready);
    }
    delay(100);
  }
}

esp_err_t page(httpd_req_t *request) {
  if (!onCameraAp(request)) return httpd_resp_send_404(request);
  if (!validHost(request)) return httpd_resp_send_err(request, HTTPD_403_FORBIDDEN, "Open http://192.168.4.1/wifi/setup.");
  State ready = State::Ready;
  if (!state.compare_exchange_strong(ready, State::Busy)) return httpd_resp_send_err(request, HTTPD_403_FORBIDDEN, "Setup is closing.");
  const auto response = render(request, setupNotice);
  state.store(State::Ready);
  return response;
}

esp_err_t submit(httpd_req_t *request) {
  if (!onCameraAp(request)) return httpd_resp_send_404(request);
  if (!validHost(request)) return httpd_resp_send_err(request, HTTPD_403_FORBIDDEN, "Open http://192.168.4.1/wifi/setup.");
  State ready = State::Ready;
  if (!state.compare_exchange_strong(ready, State::Busy)) return httpd_resp_send_err(request, HTTPD_403_FORBIDDEN, "Setup is closing.");
  const auto response = handleForm(request);
  State busy = State::Busy;
  state.compare_exchange_strong(busy, State::Ready);
  return response;
}

}  // namespace wifi_provisioning
