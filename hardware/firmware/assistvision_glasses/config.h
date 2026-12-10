#pragma once

// Arduino's "AI Thinker ESP32-CAM" target defines ARDUINO_ESP32_DEV.
// Both maps follow Espressif's CameraWebServer/camera_pins.h.
#if defined(ARDUINO_ESP32_DEV) && defined(CONFIG_IDF_TARGET_ESP32)
#define CAM_PIN_PWDN  32
#define CAM_PIN_RESET -1
#define CAM_PIN_XCLK   0
#define CAM_PIN_SIOD  26
#define CAM_PIN_SIOC  27
#define CAM_PIN_D7    35
#define CAM_PIN_D6    34
#define CAM_PIN_D5    39
#define CAM_PIN_D4    36
#define CAM_PIN_D3    21
#define CAM_PIN_D2    19
#define CAM_PIN_D1    18
#define CAM_PIN_D0     5
#define CAM_PIN_VSYNC 25
#define CAM_PIN_HREF  23
#define CAM_PIN_PCLK  22

// GPIO13 is available with the microSD interface unused. GPIO0 is camera XCLK.
#define BUTTON_PIN      13
#define LED_PIN         33   // red status LED, active LOW
#define DEFAULT_FRAME_SIZE FRAMESIZE_SVGA
#elif defined(CONFIG_IDF_TARGET_ESP32S3)
// Seeed Studio XIAO ESP32S3 Sense.
#define CAM_PIN_PWDN  -1
#define CAM_PIN_RESET -1
#define CAM_PIN_XCLK  10
#define CAM_PIN_SIOD  40
#define CAM_PIN_SIOC  39
#define CAM_PIN_D7    48
#define CAM_PIN_D6    11
#define CAM_PIN_D5    12
#define CAM_PIN_D4    14
#define CAM_PIN_D3    16
#define CAM_PIN_D2    18
#define CAM_PIN_D1    17
#define CAM_PIN_D0    15
#define CAM_PIN_VSYNC 38
#define CAM_PIN_HREF  47
#define CAM_PIN_PCLK  13

// Capture button: a 6x6 mm tact switch between pad D1 and GND. The on-board
// BOOT button (GPIO0) also works, so the glasses run with no extra button.
#define BUTTON_PIN      2   // D1
#define BOOT_BUTTON_PIN 0
#define LED_PIN        21   // user LED, active LOW (shared with the unused SD CS)
#define DEFAULT_FRAME_SIZE FRAMESIZE_UXGA
#else
#error "Select AI Thinker ESP32-CAM or XIAO_ESP32S3."
#endif

// One press = one burst. Turn the head slowly across the plate while the LED
// blinks so the frames see the food from slightly different angles.
#define BURST_FRAMES   13
#define BURST_GAP_MS   350
#define MAX_FRAMES     16
#define DEFAULT_JPEG_QUALITY 10   // esp32-camera scale: lower = better (E4: heavy JPEG breaks SfM)
