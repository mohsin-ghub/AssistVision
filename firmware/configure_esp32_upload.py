"""Create a shared, local ESP32 upload configuration without printing its token."""

import argparse
import os
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from secrets import token_hex


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flask_ip", nargs="?", type=IPv4Address, help="legacy firmware only: fixed private IPv4 address")
    parser.add_argument("--port", type=int, default=5000, help="legacy firmware only: fixed HTTP port")
    args = parser.parse_args()
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if args.flask_ip is not None and not any(args.flask_ip in IPv4Network(network) for network in networks):
        parser.error("flask_ip must be a private LAN IPv4 address")
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")

    path = Path(__file__).resolve().parent / "AssistVision_Firmware" / "upload_config.h"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print("Upload configuration already exists. Automatic discovery reuses its shared token.")
        return

    with os.fdopen(fd, "w", encoding="ascii") as config:
        config.write("#pragma once\n")
        if args.flask_ip is not None:
            config.write(f'#define ESP32_UPLOAD_URL "http://{args.flask_ip}:{args.port}/capture/esp32/upload"\n')
        config.write(f'#define ESP32_UPLOAD_TOKEN "{token_hex(32)}"\n')
    print("Created the local upload configuration for Flask and the ESP32 sketch.")


if __name__ == "__main__":
    main()
