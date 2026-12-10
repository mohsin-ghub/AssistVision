# AssistVision camera glasses

A clip-on, photos-only camera for an ordinary spectacle frame. One button press
takes a 13-frame burst while the wearer turns their head across the plate. The
laptop downloads it and compares the served and cleared bursts to estimate the
**percentage eaten**.

## ESP32-CAM prototype

| Part | Use |
|---|---|
| ESP32-CAM kit with the included camera | Camera and Wi-Fi. The firmware assumes an AI Thinker-compatible board with PSRAM. |
| **ESP32-CAM-MB programmer board (required)** | USB flashing and serial monitoring. |
| TP4056 USB Type-C charger with battery protection | Charges and protects the single LiPo cell. |
| MT3608 boost converter | Provides 5 V to the ESP32-CAM. |
| Flat 3.7 V, 400–600 mAh LiPo | Wearable power source. |
| 6 × 6 mm momentary push button | Starts a capture burst. |
| Thin wires, heat-shrink and foam tape | Wiring, insulation and mounting. |

1. Seat the included camera ribbon. Plug the ESP32-CAM into the **ESP32-CAM-MB** and connect the programmer to your computer with a USB data cable. In Arduino IDE, select **AI Thinker ESP32-CAM** in the Espressif ESP32 core. Copy the sketch's `secrets.example.h` to `secrets.h` and enter the 2.4 GHz Wi-Fi credentials. Upload `assistvision_glasses.ino` and read the IP address at 115200 baud.
2. Connect the push button between **GPIO13** and **GND**. Leave microSD unused. GPIO0 supplies the camera clock during normal operation. The small red status LED uses GPIO33. [Espressif camera pin map](https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/Camera/CameraWebServer/camera_pins.h)
3. Disconnect USB and remove the programmer before connecting battery power. Set the charger's current to the cell manufacturer's allowed charge current before connecting the LiPo to **B+ / B−**. Check polarity. Connect the protected **OUT+ / OUT−** terminals to the MT3608 input. With the ESP32-CAM disconnected, measure and adjust the MT3608 output to **5.0 V**, then connect it to the camera board's **5V / GND** pins. Disconnect the boost converter from the charger output while charging so the load cannot interfere with charge termination.
4. Insulate the joints and mount the parts with foam tape after a bench test. Check fit and strain relief using the actual modules. The paper's XIAO CAD has different board and port dimensions.
5. Run `python src/glasses_client.py --host <camera-ip> status`. Check that it reports a sensor and free PSRAM, then run `python src/glasses_client.py --host <camera-ip> meal --id bench-test --phase served --wait-button` and press the button. Check that all 13 JPEGs are saved, then repeat with `--phase cleared`. The ESP32-CAM firmware starts at SVGA (800 × 600) to leave more memory for the burst. Verify full bursts and stable power before collecting meal data.

## XIAO ESP32S3 Sense paper design

| Path | What |
|---|---|
| `cad/glasses_mount.py` | Parametric CadQuery source (edit `temple_t`/`temple_h` for your frame) |
| `cad/out/*.stl` | Print-ready parts; `*__assembly_pose.stl` and the STEP are the assembled layout |
| `render/render_glasses.py` | Blender studio renders and turntable frames |
| `tutorial/tutorial.html` → `AssistVision_glasses_build_guide.pdf` (built with Chrome headless) | Illustrated build guide |
| `../firmware/assistvision_glasses/` | Shared firmware with board-specific pins for XIAO and ESP32-CAM |
| `../../src/glasses_client.py` | Host client: `meal --id ... --phase served|cleared` |

Regenerate:

```bash
python hardware/glasses/cad/glasses_mount.py            # needs cadquery (numpy<2)
blender -b -P hardware/glasses/render/render_glasses.py -- --mode hero --out hero.png
google-chrome --headless --print-to-pdf=guide.pdf hardware/glasses/tutorial/tutorial.html
```

The XIAO firmware previously compiled with ESP32 Arduino core 3.3.12
(`esp32:esp32:XIAO_ESP32S3:PSRAM=opi`). The XIAO CAD solids were validated,
and the host client was tested against a simulated device. The ESP32-CAM
prototype still needs bench verification.
