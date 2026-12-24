#!/usr/bin/env python3
"""Provision a HomeWizard P1 Meter over its setup Wi-Fi. SPDX-License-Identifier: 0BSD."""

import argparse
import getpass
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import sys
import tempfile
import urllib.request
import warnings

CA_URL = (
    "https://api-documentation.homewizard.com/assets/files/"
    "homewizard-ca-cert-56d062ef8e71d1038f464ea905d42fc6.pem"
)
CA_SHA256 = "5b65bb81677e3c64929ae61c8521499b0bd9422df5fadbf971b4a169fe38bb19"
CA_FILE = Path(__file__).resolve().with_name("homewizard-ca.pem")


class SetupError(Exception):
    """A message that is safe to show in the terminal."""


def checked_ca(pem):
    if hashlib.sha256(pem).hexdigest() != CA_SHA256:
        raise SetupError("Unexpected HomeWizard CA file. Check the upstream certificate.")
    return pem.decode("ascii")


def prepare():
    with urllib.request.urlopen(CA_URL, timeout=15) as response:
        pem = response.read(16384)
    checked_ca(pem)
    with tempfile.TemporaryDirectory(dir=CA_FILE.parent) as temp:
        temporary = Path(temp) / CA_FILE.name
        with temporary.open("wb") as out:
            out.write(pem)
        os.replace(temporary, CA_FILE)
    print("HomeWizard CA ready. You can now join P1meterSetup.")


def tls_context():
    if not CA_FILE.is_file():
        raise SetupError("Run 'python3 p1.py prepare' while online first.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=checked_ca(CA_FILE.read_bytes()))
    # The certificate identifies an appliance, not its temporary IP address.
    # Check that name before sending any HTTP request, including on reconnect.
    context.check_hostname = False
    return context


def appliance_id(cert):
    names = [value for group in cert["subject"] for key, value in group if key == "commonName"]
    if len(names) == 1:
        match = re.fullmatch(r"appliance/p1dongle/([0-9a-fA-F]{12})", names[0])
        if match:
            return match[1].lower()
    raise SetupError("The server certificate does not identify a P1 Meter.")


def private_ip(value):
    address = ipaddress.IPv4Address(value)
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not any(address in ipaddress.ip_network(block) for block in networks):
        raise SetupError("Use the meter's private IPv4 address.")
    return str(address)


def serial_number(value):
    serial = str(value).replace(":", "").replace("-", "").lower()
    if not re.fullmatch("[0-9a-f]{12}", serial):
        raise SetupError("Expected the meter's 12 hexadecimal serial digits.")
    return serial


class Meter:
    def __init__(self, address, serial=None):
        self.address = private_ip(address)
        self.serial = serial
        self.context = tls_context()

    def request(self, path, *, payload=None, v2=False):
        conn = http.client.HTTPSConnection(self.address, context=self.context, timeout=15)
        try:
            conn.connect()
            peer = appliance_id(conn.sock.getpeercert())
            if self.serial is None:
                if path != "/" or payload is not None:
                    raise SetupError("Identify the P1 before continuing.")
            elif self.serial != peer:
                raise SetupError("P1 identity changed. Stopping before sending data.")

            headers = {"Accept": "application/json", "Connection": "close"}
            if v2:
                headers["X-Api-Version"] = "2"
            if payload is None:
                conn.request("GET", path, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                conn.request("POST", path, json.dumps(payload).encode(), headers)
            response = conn.getresponse()
            raw = response.read(65537)
            if v2 and response.status == 401:
                return None
            if response.status != 200:
                raise SetupError(f"{path} returned HTTP {response.status}.")
            if len(raw) > 65536:
                raise SetupError(f"Unexpectedly large reply from {path}.")
            data = json.loads(raw)
            if self.serial is None:
                if (not isinstance(data, dict) or data.get("product_type") != "p1dongle"
                        or serial_number(data.get("mac_address")) != peer):
                    raise SetupError("Device information does not match the P1 certificate.")
                self.serial = peer
            return data
        finally:
            conn.close()


def require_secured_network(rows, ssid):
    if not isinstance(rows, list):
        raise SetupError("Unexpected Wi-Fi scan response.")
    matches = [row for row in rows if isinstance(row, dict) and row.get("ssid") == ssid]
    if not matches:
        raise SetupError("SSID missing from the P1 scan. Check spelling, case and 2.4 GHz coverage.")
    if any(row.get("secured") is not True for row in matches):
        raise SetupError("Choose a secured network. The scan showed open or ambiguous security.")


def verify(address, serial):
    meter = Meter(address, serial)
    data = meter.request("/api", v2=True)
    if data is None:
        print("Same P1 verified over TLS. The local API requires authorization (HTTP 401).")
    elif isinstance(data, dict) and "product_type" in data:
        print("Same P1 verified over TLS. The local API returned device information.")
    else:
        raise SetupError("P1 certificate matched, but the LAN API response was unexpected.")


def setup(address, check_only):
    meter = Meter(address)
    meter.request("/")
    print("HomeWizard certificate and P1 device information match.")
    expected = input("Serial from device, if available (Enter skips label check): ").strip()
    if expected and serial_number(expected) != meter.serial:
        raise SetupError("The label and connected P1 differ.")
    ssid = input("Exact destination Wi-Fi name: ")
    if not 1 <= len(ssid.encode()) <= 32:
        raise SetupError("Expected a Wi-Fi name of 1 to 32 bytes.")
    require_secured_network(meter.request("/wifi/networks"), ssid)
    print("The P1 sees the exact network and marks it as secured.")
    if check_only:
        return
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Destination Wi-Fi password (hidden): ")
    if not 8 <= len(password) <= 63 or not password.isascii() or not password.isprintable():
        raise SetupError("This tool supports 8 to 63 printable ASCII characters.")
    if input("Type JOIN to send these settings once: ") != "JOIN":
        print("Cancelled before submitting settings.")
        return

    try:
        response = meter.request("/wifi/connect", payload={"ssid": ssid, "password": password})
        if (isinstance(response, dict) and response.get("ssid") == ssid
                and response.get("status") in ("connecting", "connected")):
            print("P1 reports", response["status"])
        else:
            print("Unexpected reply. Check the router before retrying.")
    except (OSError, http.client.HTTPException):
        print("Connection interrupted. The result is unknown. Check the router before retrying.")

    print("Join the destination Wi-Fi on this computer and find the P1 in the router's client list.")
    lan = input("P1 LAN IPv4 address to verify now (Enter skips): ").strip()
    if lan:
        verify(lan, meter.serial)
    else:
        print("LAN connection unverified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare", help="download and check the public HomeWizard CA")
    join = commands.add_parser("setup", help="connect to the P1 setup server")
    join.add_argument("--address", default="192.168.4.1", help="P1 setup IPv4 address")
    join.add_argument("--check-only", action="store_true", help="verify the P1 and scan without writing")
    commands.add_parser("verify", help="check the P1 certificate and API on the destination LAN")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    elif args.action == "setup":
        setup(args.address, args.check_only)
    else:
        verify(input("P1 LAN IPv4 address: ").strip(), serial_number(input("P1 serial: ").strip()))


if __name__ == "__main__":
    try:
        main()
    except SetupError as exc:
        sys.exit(str(exc))
    except getpass.GetPassWarning:
        sys.exit("A terminal with hidden input is required.")
    except ssl.SSLCertVerificationError:
        sys.exit("Certificate validation failed. Check the CA file and computer clock.")
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
        sys.exit(f"Could not complete the check ({type(exc).__name__}). Check Wi-Fi and the address.")
    except (KeyboardInterrupt, EOFError):
        sys.exit("Interrupted. If you already typed JOIN, check the router before retrying.")
