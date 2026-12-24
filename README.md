# HomeWizard P1 Wi-Fi setup from a computer

Join a HomeWizard P1 Meter to a secured 2.4 GHz network using a laptop and
Python 3.10 or later. This unofficial tool uses the Python standard library.
It needs no mobile app or cloud login. You switch Wi-Fi manually.

A Linux laptop successfully provisioned one USB-powered P1 running firmware
`6.0208` using the HTTPS sequence below, then verified the same reader on
the WPA2 network by mDNS and TLS. The compact script in this repository
implements that sequence. The setup endpoints are undocumented and may
change. The [manufacturer's installation guide](https://helpdesk.homewizard.com/en/articles/5936058-how-to-install-the-p1-meter)
describes the supported app workflow.

## Quick start

Download this repository and open a terminal in its directory. Keep this
guide open locally while the laptop is offline.

1. **While online**, download the public HomeWizard CA certificate. The
   script checks the file against a pinned SHA-256 digest and saves it
   beside the script.

   ```sh
   python3 p1.py prepare
   ```

2. Power the P1. Hold its button until the ring flashes blue. Join
   **P1meterSetup** in the computer's Wi-Fi settings using the setup
   password in the manufacturer's installation guide. Stay connected
   if the operating system reports no internet. If you have several P1
   readers, put only the intended one in setup mode.

3. **While connected to the P1**, run the following command.

   ```sh
   python3 p1.py setup
   ```

   Enter the serial from the label if available. Enter the destination
   network name exactly, including case and spaces. The script checks
   that the P1 sees it as secured. Enter the Wi-Fi password at the hidden
   terminal prompt. Type `JOIN` to submit once. The script accepts 8 to 63
   printable ASCII characters for the passphrase. It does not save the
   password, print complete network lists or log device replies.

   To check the device and network without sending settings, use
   `python3 p1.py setup --check-only`. If the setup gateway differs from
   `192.168.4.1`, pass its private IPv4 address with `--address`.

4. **Verify the join.** When prompted, switch the computer to the destination
   Wi-Fi. Find the P1's new IPv4 address in your router's client list and
   type it into the waiting terminal. The tool checks the original P1 identity
   again. You can also verify later using the LAN address and device serial.

   ```sh
   python3 p1.py verify
   ```

If the setup connection drops after submission, check the router before
trying again. A guest network can isolate clients. A reader can have a DHCP
lease even if a laptop cannot reach it. Put the reader and any local collector
on a network that permits communication between them.

## Observed setup API

Requests go directly to the P1's DHCP gateway over HTTPS on TCP port 443.
The setup server returned these responses without a local API token.
The examples use synthetic values.

| Request | Observed reply |
| --- | --- |
| `GET /` | HTTP 200 with `product_type`, `product_name`, `mac_address` and `firmware_version` |
| `GET /wifi/networks` | HTTP 200 with a JSON array, sometimes after several seconds |
| `POST /wifi/connect` | HTTP 200 with a pending status and the requested SSID |
| `GET /wifi/connect` | HTTP 405 before and after submission |
| `GET /api` | HTTP 404 in setup mode, including with the v2 header |

A scan entry looks like this.

```json
[{ "ssid": "Example WiFi", "strength": 70, "secured": true }]
```

Send the exact SSID and passphrase as JSON with `Content-Type: application/json`
to `POST /wifi/connect`.

```json
{ "ssid": "Example WiFi", "password": "<your Wi-Fi passphrase>" }
```

The response acknowledges the request.

```json
{ "status": "connecting", "ssid": "Example WiFi" }
```

**Check the destination LAN before declaring success.** An open network
also appeared in the scan with `secured: false`. Two empty-password requests
returned `connecting` without a verified join. The protected trial used a
different SSID and network policy. HomeWizard lists [WPA2 or WPA3 as required](https://helpdesk.homewizard.com/en/articles/5936315-i-have-problems-connecting-the-device-to-the-app-what-can-i-do).

## TLS and the local API

The script validates the certificate chain against the
[HomeWizard CA](https://api-documentation.homewizard.com/docs/v2/authorization/).
The certificate common name is `appliance/p1dongle/<serial>`. The script
compares that identity with the MAC returned by the setup server, checks
the optional label value, and verifies the same identity on every subsequent
TLS connection before sending data. If the CA pin changes, check the
manufacturer's published certificate before updating the pin.

Once the reader joins Wi-Fi, [discover it](https://api-documentation.homewizard.com/docs/discovery/)
via `_homewizard._tcp` or the router. For example, on Linux with Avahi:

```sh
avahi-browse -rt _homewizard._tcp
```

This command displays local identifiers. Keep its output private.

The LAN API uses HTTPS with `X-Api-Version: 2`. On the tested P1,
unauthenticated requests to `GET /api`, `GET /api/system` and
`GET /api/measurement` returned HTTP 401. After TLS identity verification,
that response verifies reachability. Wi-Fi setup and authorizing an
application to read energy data are separate steps.

For a local integration, follow the [button authorization procedure](https://api-documentation.homewizard.com/docs/v2/authorization/).
An application requests `POST /api/user` with a unique name such as
`{"name":"local/example-reader"}`. When the reader asks for physical
authorization, press the P1 button once and repeat the request within
30 seconds. Store the returned token privately. Reusing an existing
application name replaces its token. Send the token as a Bearer credential
for [measurements](https://api-documentation.homewizard.com/docs/v2/measurement/),
including instantaneous `power_w` and cumulative `energy_import_kwh` when
available. This Wi-Fi tool stops at LAN verification and creates no API user.

## License

[BSD Zero Clause (0BSD)](LICENSE) covers the original code and documentation.
The separately downloaded CA certificate comes from HomeWizard.
