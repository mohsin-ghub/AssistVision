#include <Arduino.h>
#include <atomic>
#include <cstring>
#include "esp_camera.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <WiFi.h>
#include "lwip/sockets.h"

// The board header selects the AI Thinker pin map. Credentials are local to this sketch.
#include "board_config.h"
#include "secrets.h"
#include "server_discovery.h"
#include "jpeg_upload.h"
#include "wifi_credentials.h"
#include "wifi_provisioning.h"
#include "wifi_setup_form.h"

#if __has_include("upload_config.h")
#include "upload_config.h"
#else
#define ESP32_UPLOAD_TOKEN ""
#endif

// CameraWebServer handlers and flash LED setup are defined in app_httpd.cpp.
void startCameraServer(esp_err_t (*setupPage)(httpd_req_t *), esp_err_t (*setupSubmit)(httpd_req_t *));
void setupLedFlash();

constexpr uint8_t BUTTON_PIN = 13;
constexpr unsigned long BUTTON_DEBOUNCE_MS = 50;
constexpr int UPLOAD_TIMEOUT_MS = 3000;
constexpr size_t UPLOAD_MAX_BYTES = 4 * 1024 * 1024;
constexpr unsigned long STATION_ATTEMPT_MS = 12000;
constexpr unsigned long STATION_RETRY_MS = 5000;

static bool lastButtonReading;
static bool buttonPressed;
static unsigned long lastButtonChangeMs;
static TaskHandle_t buttonCaptureTask = nullptr;
static std::atomic<uint32_t> stationIpEvents{ 0 };

// Set true to force the camera AP for development or testing.
constexpr bool USE_ACCESS_POINT = false;
constexpr char AP_SSID[] = "AssistVision_CAM";
const IPAddress AP_IP(192, 168, 4, 1);
const IPAddress AP_SUBNET(255, 255, 255, 0);

struct UploadResult {
  int httpCode;
  const char *status;
};

static bool startAccessPoint() {
  const DiscoveryPause pause;
  if (!wifi_setup::validApPassword(apPassword)) {
    Serial.println("Wi-Fi AP failed: set an AP password of 8 to 63 printable ASCII characters in secrets.h.");
    return false;
  }
  if (!WiFi.mode(WIFI_AP)) {
    Serial.println("Wi-Fi AP failed: could not enable Access Point mode.");
    return false;
  }
  if (!WiFi.softAPConfig(AP_IP, AP_IP, AP_SUBNET)) {
    Serial.println("Wi-Fi AP failed: could not configure 192.168.4.1/24.");
    WiFi.mode(WIFI_OFF);
    return false;
  }
  if (!WiFi.softAP(AP_SSID, apPassword)) {
    Serial.println("Wi-Fi AP failed: could not start AssistVision_CAM.");
    WiFi.mode(WIFI_OFF);
    return false;
  }
  return true;
}

static bool startStation() {
  // Only the explicit post-connection save may persist Station credentials.
  WiFi.persistent(false);
  if (!WiFi.mode(WIFI_STA)) {
    Serial.println("Wi-Fi Station failed: could not enable Station mode.");
    return false;
  }
  WiFi.setAutoReconnect(false);  // The Station worker owns retries and network selection.
  WiFi.setSleep(false);
  return true;
}

static bool connectStationNetwork(const char *network, const char *passphrase) {
  const DiscoveryPause pause;
  const bool wasAssociated = WiFi.STA.connected();
  if (!WiFi.disconnect(false, false, 500) && wasAssociated) return false;
  const uint32_t previousIpEvents = stationIpEvents.load();
  WiFi.begin(network, passphrase);
  const unsigned long started = millis();
  while (millis() - started < STATION_ATTEMPT_MS) {
    if (stationIpEvents.load() != previousIpEvents && WiFi.status() == WL_CONNECTED) {
      wifi_ap_record_t accessPoint = {};
      if (esp_wifi_sta_get_ap_info(&accessPoint) == ESP_OK && std::strncmp(reinterpret_cast<const char *>(accessPoint.ssid), network, sizeof(accessPoint.ssid)) == 0) {
        return true;
      }
    }
    delay(100);
  }
  WiFi.disconnect(false, false, 500);
  return false;
}

static void printCameraAddress(const IPAddress &ip, bool accessPoint) {
  Serial.printf("Wi-Fi mode: %s\n", accessPoint ? "Access Point (AP)" : "Station (STA)");
  if (!USE_ACCESS_POINT && !accessPoint) {
    wifi_ap_record_t accessPoint = {};
    if (esp_wifi_sta_get_ap_info(&accessPoint) == ESP_OK) {
      // The associated AP record has its own SSID field, separate from credentials.
      Serial.print("Wi-Fi SSID: ");
      Serial.write(accessPoint.ssid, strnlen(reinterpret_cast<const char *>(accessPoint.ssid), 32));
      Serial.println();
    }
  }
  Serial.print("IP address: ");
  Serial.println(ip);
  Serial.print("Camera Ready! Use 'http://");
  Serial.print(ip);
  Serial.println("' to connect");
}

static void maintainStationConnection(void *) {
  using namespace wifi_credentials;
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      Networks saved = {};
      const LoadResult source = load(saved);
      ConnectionResult result;
      if (saved.count > 0) {
        Serial.printf("Wi-Fi Station: trying up to %u saved networks.\n", static_cast<unsigned>(saved.count));
        result = connectSaved(saved, source, connectStationNetwork);
      } else {
        if (source == LoadResult::Invalid) Serial.println("Wi-Fi storage: saved record is invalid.");
        if (source == LoadResult::Unavailable) Serial.println("Wi-Fi storage: unavailable or uninitialized.");
        Serial.println("Wi-Fi Station: trying initial fallback credentials.");
        result = connectAndSave(ssid, password, connectStationNetwork);
      }
      if (result.connected) {
        if (result.storage == WriteResult::Saved) Serial.println("Wi-Fi storage: saved networks updated.");
        else if (result.storage != WriteResult::Unchanged) Serial.println("Wi-Fi storage: saved networks could not be updated.");
        printCameraAddress(WiFi.localIP(), false);
      } else {
        Serial.println("Wi-Fi Station: connection attempts finished. Starting AssistVision_CAM.");
        if (startAccessPoint()) {
          printCameraAddress(WiFi.softAPIP(), true);
          wifi_provisioning::run(connectStationNetwork);
          if (WiFi.status() == WL_CONNECTED) printCameraAddress(WiFi.localIP(), false);
        } else {
          WiFi.mode(WIFI_STA);
          delay(STATION_RETRY_MS);
        }
      }
    }
    delay(500);
  }
}

static UploadResult uploadButtonJpeg(const uint8_t *data, size_t size) {
  if (size > UPLOAD_MAX_BYTES) {
    return { 0, "failed: JPEG exceeds 4 MiB" };
  }

  char url[64];
  ifreq interface = {};
  if (const char *failure = discoverUploadUrl(ESP32_UPLOAD_TOKEN, url, sizeof(url), interface)) {
    return { 0, failure };
  }
  esp_http_client_config_t config = {};
  config.url = url;
  config.method = HTTP_METHOD_POST;
  config.timeout_ms = UPLOAD_TIMEOUT_MS;
  config.if_name = &interface;
  config.disable_auto_redirect = true;
  config.max_authorization_retries = -1;
  esp_http_client_handle_t http = esp_http_client_init(&config);
  if (!http) {
    return { 0, "failed: HTTP client could not start" };
  }

  int httpCode = 0;
  if (esp_http_client_set_header(http, "Content-Type", "image/jpeg") == ESP_OK && esp_http_client_set_header(http, "Authorization", "Bearer " ESP32_UPLOAD_TOKEN) == ESP_OK) {
    const unsigned long started = millis();
    const auto ready = [http, started]() {
      const unsigned long elapsed = millis() - started;
      return elapsed < UPLOAD_TIMEOUT_MS && discoveredNetworkCurrent() && esp_http_client_set_timeout_ms(http, UPLOAD_TIMEOUT_MS - elapsed) == ESP_OK;
    };
    httpCode = jpeg_upload::sendOnce(
      data, size, ready,
      [http](size_t bytes) {
        return esp_http_client_open(http, static_cast<int>(bytes)) == ESP_OK;
      },
      [http](const uint8_t *chunk, size_t bytes) {
        return esp_http_client_write(http, reinterpret_cast<const char *>(chunk), static_cast<int>(bytes));
      },
      [http]() {
        return esp_http_client_fetch_headers(http) >= 0 ? esp_http_client_get_status_code(http) : 0;
      });
  }
  esp_http_client_cleanup(http);

  if (httpCode == 201) {
    return { httpCode, "succeeded" };
  }
  invalidateDiscoveredServer();
  if (httpCode == 401 || httpCode == 403) {
    return { httpCode, "failed: authentication or access denied" };
  }
  if (httpCode > 0) {
    return { httpCode, "failed: server did not return 201" };
  }
  if (!discoveredNetworkCurrent()) {
    return { 0, "failed: Wi-Fi interface changed during upload" };
  }
  return { 0, "failed: no HTTP response (connection, send, or timeout)" };
}

static void captureButtonJpegs(void *) {
  for (;;) {
    // Consume one notification per press and keep frame waits off the button polling loop.
    if (!ulTaskNotifyTake(pdFALSE, pdMS_TO_TICKS(250))) {
      pollServerDiscovery(ESP32_UPLOAD_TOKEN);
      continue;
    }
    const unsigned long startedAt = millis();

    // The camera driver's frame queue gives each caller exclusive ownership until return.
    camera_fb_t *frame = esp_camera_fb_get();
    if (!frame) {
      Serial.printf("Button capture failed: no frame (%lu ms)\n", millis() - startedAt);
      continue;
    }

    const size_t size = frame->len;
    const size_t width = frame->width;
    const size_t height = frame->height;
    const uint8_t *data = frame->buf;
    const bool validJpeg = frame->format == PIXFORMAT_JPEG && data && size > 4 && width && height && data[0] == 0xFF && data[1] == 0xD8 && data[size - 2] == 0xFF && data[size - 1] == 0xD9;
    const unsigned long captureDuration = millis() - startedAt;
    if (!validJpeg) {
      esp_camera_fb_return(frame);
      Serial.printf("Button capture failed: invalid JPEG (%lu ms)\n", captureDuration);
      continue;
    }

    const unsigned long uploadStartedAt = millis();
    const UploadResult upload = uploadButtonJpeg(data, size);
    const unsigned long uploadDuration = millis() - uploadStartedAt;
    esp_camera_fb_return(frame);

    Serial.printf("Button capture succeeded: %zu bytes, %zux%zu, %lu ms\n", size, width, height, captureDuration);
    Serial.printf("Button upload %s: %zu bytes, HTTP %d, %lu ms\n", upload.status, size, upload.httpCode, uploadDuration);
  }
}

void setup() {
  // Boot diagnostics and camera address for the Arduino Serial Monitor.
  Serial.begin(115200);
  Serial.setDebugOutput(true);
  // The SDK's HTTP debug trace includes raw request headers.
  esp_log_level_set("HTTP_CLIENT", ESP_LOG_WARN);
  Serial.println();

  // Use the physical level at startup as the baseline for button events.
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  lastButtonReading = digitalRead(BUTTON_PIN) == LOW;
  buttonPressed = lastButtonReading;
  lastButtonChangeMs = millis();

  // Configure camera pins, JPEG capture and frame buffer defaults.
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  // Reserve room for larger /control frames on PSRAM boards, then select VGA below.
  config.frame_size = FRAMESIZE_VGA;
  config.pixel_format = PIXFORMAT_JPEG;  // for streaming
  //config.pixel_format = PIXFORMAT_RGB565; // for face detection/recognition
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  config.fb_location = CAMERA_FB_IN_DRAM;
  config.jpeg_quality = 10;
  config.fb_count = 1;
  config.jpeg_buffer_size = 0;

  // Use PSRAM for larger, higher-quality JPEG buffers when available.
  if (config.pixel_format == PIXFORMAT_JPEG) {
    if (psramFound()) {
      config.frame_size = FRAMESIZE_UXGA;
      config.fb_location = CAMERA_FB_IN_PSRAM;
      config.fb_count = 2;
      config.grab_mode = CAMERA_GRAB_LATEST;
    }
  } else {
    // Best option for face detection/recognition
    config.frame_size = FRAMESIZE_240X240;
#if CONFIG_IDF_TARGET_ESP32S3
    config.fb_count = 2;
#endif
  }

#if defined(CAMERA_MODEL_ESP_EYE)
  pinMode(13, INPUT_PULLUP);
  pinMode(14, INPUT_PULLUP);
#endif

  // Initialize the camera before applying the sensor-specific settings.
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed with error 0x%x", err);
    return;
  }

  sensor_t *s = esp_camera_sensor_get();
  // Button, HTTP stills and preview share this boot configuration.
  if (config.pixel_format == PIXFORMAT_JPEG) {
    int result = s->set_framesize(s, FRAMESIZE_VGA);
    if (s->id.PID == OV3660_PID) {
      result |= s->set_vflip(s, 1);
      result |= s->set_brightness(s, 1);
      result |= s->set_saturation(s, 0);
      result |= s->set_contrast(s, 0);
      result |= s->set_sharpness(s, 1);
      result |= s->set_exposure_ctrl(s, 1);
      result |= s->set_gain_ctrl(s, 1);
      result |= s->set_whitebal(s, 1);
    }
    Serial.printf("Camera VGA setup: %s, %s, %u buffer(s)\n",
                  result == 0 ? "OK" : "check /status",
                  config.fb_location == CAMERA_FB_IN_PSRAM ? "PSRAM" : "DRAM",
                  static_cast<unsigned>(config.fb_count));
  }

#if defined(CAMERA_MODEL_M5STACK_WIDE) || defined(CAMERA_MODEL_M5STACK_ESP32CAM)
  s->set_vflip(s, 1);
  s->set_hmirror(s, 1);
#endif

#if defined(CAMERA_MODEL_ESP32S3_EYE)
  s->set_vflip(s, 1);
#endif

  // Set up the existing flash LED if the pin map defines one.
#if defined(LED_GPIO_NUM)
  setupLedFlash();
#endif

  WiFi.onEvent([](arduino_event_id_t event) {
    if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) stationIpEvents.fetch_add(1);
    if (event == ARDUINO_EVENT_WIFI_STA_STOP || event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED || event == ARDUINO_EVENT_WIFI_STA_LOST_IP || event == ARDUINO_EVENT_WIFI_STA_GOT_IP || event == ARDUINO_EVENT_WIFI_AP_START || event == ARDUINO_EVENT_WIFI_AP_STOP || event == ARDUINO_EVENT_WIFI_AP_STADISCONNECTED || event == ARDUINO_EVENT_WIFI_AP_STAIPASSIGNED) {
      discoveryNetworkChanged();
    }
  });

  if (USE_ACCESS_POINT) {
    if (!startAccessPoint()) {
      WiFi.mode(WIFI_OFF);
      Serial.println("Camera web server not started.");
      return;
    }
  } else if (!startStation()) {
    Serial.println("Camera web server not started.");
    return;
  }

  // Keep GET /capture on port 80 and GET /stream on port 81 for AssistVision.
  startCameraServer(USE_ACCESS_POINT ? nullptr : wifi_provisioning::page,
                    USE_ACCESS_POINT ? nullptr : wifi_provisioning::submit);

  // Match the HTTP tasks' priority so streaming does not outrank a waiting button capture.
  if (xTaskCreate(captureButtonJpegs, "button_capture", 4096, nullptr, tskIDLE_PRIORITY + 5, &buttonCaptureTask) != pdPASS) {
    buttonCaptureTask = nullptr;
    Serial.println("Button capture task could not start");
  }

  if (USE_ACCESS_POINT) {
    printCameraAddress(WiFi.softAPIP(), true);
  } else if (xTaskCreate(maintainStationConnection, "station_wifi", 6144, nullptr, tskIDLE_PRIORITY + 1, nullptr) != pdPASS) {
    Serial.println("Wi-Fi Station: connection task could not start.");
  }
}

void loop() {
  // CameraWebServer handles requests in its own tasks.
  const bool reading = digitalRead(BUTTON_PIN) == LOW;
  const unsigned long now = millis();

  if (reading != lastButtonReading) {
    lastButtonReading = reading;
    lastButtonChangeMs = now;
  }

  if (reading != buttonPressed && now - lastButtonChangeMs >= BUTTON_DEBOUNCE_MS) {
    buttonPressed = reading;
    Serial.print(buttonPressed ? "Button pressed\r\n" : "Button released\r\n");
    if (buttonPressed) {
      if (buttonCaptureTask) {
        xTaskNotifyGive(buttonCaptureTask);
      } else {
        Serial.println("Button capture failed: task unavailable");
      }
    }
  }
}
