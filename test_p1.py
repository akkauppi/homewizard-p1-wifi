"""Offline regression tests for P1 identity and one-shot submission. SPDX-License-Identifier: 0BSD."""

import json
import ssl
import unittest
from unittest.mock import Mock, patch

import p1

SERIAL = "000000000001"
NETWORK = "Example WiFi"


def connection(data, serial=SERIAL, status=200):
    peer = Mock()
    name = "appliance/p1dongle/" + serial
    peer.sock.getpeercert.return_value = {"subject": ((("commonName", name),),)}
    response = peer.getresponse.return_value
    response.status = status
    response.read.return_value = json.dumps(data).encode()
    return peer


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = connection({"product_type": "p1dongle", "mac_address": SERIAL})
        self.scan = connection([{"ssid": NETWORK, "secured": True}])
        self.submit = connection({"ssid": NETWORK, "status": "connecting"})
        for target, value in [
            ("p1.tls_context", ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)),
            ("p1.getpass.getpass", "example-only"),
        ]:
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def run_setup(self, peers, answers):
        with patch("p1.http.client.HTTPSConnection", side_effect=peers):
            with patch("builtins.input", side_effect=answers), patch("builtins.print"):
                p1.setup("192.168.4.1", False)

    def test_submit_once_and_verify_authenticated_endpoint(self):
        lan = connection({}, status=401)
        self.run_setup([self.root, self.scan, self.submit, lan],
                       [SERIAL, NETWORK, "JOIN", "192.168.1.20"])
        self.submit.request.assert_called_once()
        method, path, body, headers = self.submit.request.call_args.args
        self.assertEqual((method, path), ("POST", "/wifi/connect"))
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(body), {"ssid": NETWORK, "password": "example-only"})
        self.assertEqual(lan.request.call_args.kwargs["headers"]["X-Api-Version"], "2")

    def test_changed_certificate_blocks_password(self):
        other = connection({}, serial="000000000002")
        with self.assertRaises(p1.SetupError):
            self.run_setup([self.root, self.scan, other], [SERIAL, NETWORK, "JOIN"])
        other.request.assert_not_called()

    def test_reject_ambiguous_open_or_missing_ssid(self):
        protected = {"ssid": NETWORK, "secured": True}
        unsecured = {"ssid": NETWORK, "secured": False}
        for rows in ([], [unsecured], [protected, unsecured], [{"ssid": NETWORK}]):
            with self.assertRaises(p1.SetupError):
                p1.require_secured_network(rows, NETWORK)

    def test_interrupted_submission_is_never_retried(self):
        self.submit.getresponse.side_effect = ConnectionResetError
        self.run_setup([self.root, self.scan, self.submit], [SERIAL, NETWORK, "JOIN", ""])
        self.submit.request.assert_called_once()

    def test_ca_pin(self):
        with self.assertRaises(p1.SetupError):
            p1.checked_ca(b"unexpected certificate")


if __name__ == "__main__":
    unittest.main()
