# Local Flask discovery and ESP32 button uploads

The AI Thinker ESP32-CAM uses the same discovery protocol in Station mode and on its `AssistVision_CAM` access point. The camera and Flask host must share a trusted private IPv4 subnet that permits broadcast and device-to-device traffic. For AP operation, join `AssistVision_CAM` from the laptop running Flask. The camera address is `192.168.4.1`, and the laptop can use its DHCP-assigned address.

## Start AssistVision

From the repository root in PowerShell:

```powershell
& .\.venv\Scripts\python.exe app\app.py --host 0.0.0.0
```

Flask starts the discovery listener after it binds HTTP. The listener runs in one background thread and closes when Flask stops. If UDP cannot bind or the shared token is missing or invalid, Flask reports the problem and keeps serving HTTP. Use `--port 5001` or another available port to change HTTP. The camera learns the actual bound port from discovery.

On Windows, allow inbound **UDP 45831** and **TCP 5000** on the trusted **Private** profile, scoped to **Local subnet**. Use the configured HTTP port if it differs from 5000. In **Windows Defender Firewall with Advanced Security → Inbound Rules → New Rule**, create a rule for each protocol and port. Existing HTTP rules can be reused. Keep Public profile access and router port forwarding disabled. AssistVision leaves firewall configuration to the operator. [Microsoft firewall rule instructions](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/configure#-create-an-inbound-port-rule)

## Install the firmware once

1. Keep `USE_ACCESS_POINT = false` in `firmware/AssistVision_Firmware/AssistVision_Firmware.ino`. Keep the existing local `secrets.h` and `upload_config.h` beside the sketch. The new firmware uses the existing shared upload token and ignores any legacy `ESP32_UPLOAD_URL` in that header.
2. If `upload_config.h` is missing on a new installation, run `& .\.venv\Scripts\python.exe firmware\configure_esp32_upload.py` once. The script generates a shared token without asking for, or storing, a laptop address. If Flask and the sketch are built on different computers, copy the same ignored header locally. Use the same token for Flask and firmware. The standard setup needs no environment override.
3. In Arduino IDE, open `firmware/AssistVision_Firmware/AssistVision_Firmware.ino`, select **Tools → Board → esp32 → AI Thinker ESP32-CAM**, select the board's serial port under **Tools → Port**, and use the existing programmer's upload procedure. Click **Upload** once. Open Serial Monitor at **115200 baud** and reset the board to run the new firmware.

## Protocol and recovery

UDP broadcast works with the Python standard library on Windows and the ESP32 core's IPv4 sockets. mDNS would still need a separate authentication exchange and depends on multicast reaching both devices. Phase 1 uses one protocol for discovery and authentication.

The camera broadcasts a small signed request to UDP **45831** on its current subnet. Flask replies directly to the requesting UDP socket using the address selected by the host's route to that camera. Flask signs that source address and its actual HTTP port. The camera verifies the signature, the fresh challenge, and the UDP source before using `POST /capture/esp32/upload`. More than one distinct authenticated IP-and-port pair makes the camera skip the upload. Each JPEG requires a fresh discovery result, so a remembered IP alone cannot authorize traffic after a DHCP change.

Version 1 uses fixed binary records. Each HMAC is HMAC-SHA256 over the preceding bytes, keyed with the existing token's ASCII bytes. The token itself is never included in a UDP packet.

| Datagram | Byte layout |
|---|---|
| Request, 56 bytes | `AVQ1` (4), random nonce (16), camera IPv4 bytes (4), HMAC (32) |
| Reply, 58 bytes | `AVR1` (4), same nonce (16), reply source IPv4 bytes (4), HTTP port in network byte order (2), HMAC (32) |

The responder checks the claimed camera address against the request source and keeps up to 512 recently answered nonces for 90 seconds. The camera accepts replies only within the current 400 ms window and only for that request's fresh nonce. Discovery and upload sockets use the selected interface. A network change invalidates the result, and AP+Station provisioning pauses discovery and uploads. Idle checks let a camera that booted first find Flask later. Failed discovery probes back off from 1 to 16 seconds. One button press sends at most one JPEG POST, including when the connection fails after the server may have accepted the image.

Authenticated discovery establishes the destination for the existing HTTP request. HTTP carries the Bearer token and JPEG without encryption, so use a trusted network. Guest Wi-Fi, client isolation, some hotspots, routed subnets, or overlapping Ethernet and Wi-Fi routes can prevent discovery. A failed photograph is released from camera memory. If Flask already accepted the POST before the connection failed, its copy remains in local storage. The camera never retries that photograph.

## Physical verification checklist

1. Connect the camera and laptop to the same trusted subnet in Station mode. Start Flask. Press the button once and verify authenticated discovery and `HTTP 201` in Serial Monitor.
2. Give the laptop a different DHCP address on that subnet. Keep the same firmware and configuration. Press once and verify another `HTTP 201`.
3. Stop and restart Flask from the normal command. Verify discovery and one accepted upload.
4. Restart the ESP32-CAM. Verify discovery and one accepted upload.
5. Restart the laptop. Start Flask from the normal command and verify one accepted upload.
6. Start the ESP32-CAM before Flask. Verify that it finds the server after Flask starts and accepts the next capture.
7. Start Flask before the ESP32-CAM and verify the same behavior.
8. Press once while Flask is unavailable. Verify a bounded failure diagnostic. Start Flask, wait for rediscovery, and verify that a new button press succeeds without replaying the failed photo.
9. Disconnect and reconnect Wi-Fi. Verify that the next capture uses fresh discovery without resetting the camera.
10. Press the button repeatedly. Compare the number of successful presses with the number of stored captures.
11. Open the existing manual still capture and live stream. Verify both during normal operation and after rediscovery.
12. With the browser closed, take another photo. Open the Dashboard and verify exactly one served estimate or Pending Review entry for the correct resident.
13. Verify that the new uploads have no confirmed intake record. Explicitly confirm one meal and check that only one meal appears for that capture.

For AP verification, exhaust the saved networks or use the forced AP build. Join `AssistVision_CAM` from the Flask laptop and start Flask with the existing Private-profile firewall rules. Confirm that Capture automatically detects `192.168.4.1`, then verify a button upload, preview, and manual capture. Repeat with Flask stopped and restarted. In the normal build, try a failed provisioning attempt and verify that the next press works after AP-only mode returns. After successful provisioning, reconnect the laptop to the Station network and verify a new button upload there.

If a test fails, record the HTTP status or discovery diagnostic and whether the network permits UDP broadcasts between clients. Keep header contents and authentication values out of the report.
