import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from auditor import change, changes, netconf_client, parser
from auditor.config import Settings
from auditor.mock_device import MockSession

ROOT = os.path.join(os.path.dirname(__file__), "..")
SAMPLE = os.path.join(ROOT, "samples", "running_config_compliant.xml")
REQUEST = os.path.join(ROOT, "changes", "l1_request.yaml")
REVERT = os.path.join(ROOT, "changes", "l1_request_revert.yaml")
BASELINE = os.path.join(ROOT, "baselines", "iosxe_baseline.yaml")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class PayloadTests(unittest.TestCase):
    def test_description_payload_uses_ietf_interfaces(self):
        c = changes.build_interface_description("TenGigabitEthernet1/0/1", "Desk <12> & co")
        root = ET.fromstring(c.payload)
        self.assertEqual(root.tag, f"{{{changes.NC_NS}}}config")
        intf = root.find(f"{{{changes.IF_NS}}}interfaces/{{{changes.IF_NS}}}interface")
        self.assertEqual(intf.findtext(f"{{{changes.IF_NS}}}description"), "Desk <12> & co")
        self.assertIn("ethernetCsmacd", intf.findtext(f"{{{changes.IF_NS}}}type"))

    def test_loopback_payload_uses_ietf_ip(self):
        c = changes.build_loopback("Loopback100", "10.100.100.1")
        root = ET.fromstring(c.payload)
        ip = root.find(f".//{{{changes.IP_NS}}}ipv4/{{{changes.IP_NS}}}address/{{{changes.IP_NS}}}ip")
        self.assertEqual(ip.text, "10.100.100.1")
        self.assertIn("softwareLoopback", c.payload)

    def test_loopback_delete_sets_nc_operation(self):
        c = changes.build_loopback("Loopback100", delete=True)
        intf = ET.fromstring(c.payload).find(f".//{{{changes.IF_NS}}}interface")
        self.assertEqual(intf.get(f"{{{changes.NC_NS}}}operation"), "delete")

    def test_banner_payload_uses_native_model(self):
        c = changes.build_banner("Authorized access only.")
        self.assertIn(changes.NATIVE_NS, c.payload)
        self.assertEqual(c.model, "Cisco-IOS-XE-native")

    def test_rejects_unsafe_requests(self):
        bad = [
            lambda: changes.build_interface_description("GigabitEthernet0/0", "x"),
            lambda: changes.build_interface_description("Te1/0/1; reload", "x"),
            lambda: changes.build_interface_description("TenGigabitEthernet1/0/1", ""),
            lambda: changes.build_loopback("Loopback0", "10.0.0.1"),
            lambda: changes.build_loopback("TenGigabitEthernet1/0/1", "10.0.0.1"),
            lambda: changes.build_loopback("Loopback100", "10.0.0.300"),
            lambda: changes.build_banner("hi ^ there"),
            lambda: changes.build_change({"type": "reload"}),
            lambda: changes.build_change({"type": "banner"}),
        ]
        for build in bad:
            with self.assertRaises(changes.ChangeError):
                build()

    def test_request_files_load(self):
        self.assertEqual([c.type for c in changes.load_request(REQUEST).changes],
                         ["interface_description", "loopback", "banner"])
        self.assertTrue(changes.load_request(REVERT).changes[1].params["delete"])


class MockSessionTests(unittest.TestCase):
    def test_merge_then_delete(self):
        device = MockSession(read(SAMPLE))
        for c in changes.load_request(REQUEST).changes:
            device.edit(c.payload)
        config = parser.xml_to_dict(device.running_xml())
        for c in changes.load_request(REQUEST).changes:
            self.assertTrue(changes.verify(c, config)[0], c.title)
        for c in changes.load_request(REVERT).changes:
            device.edit(c.payload)
        config = parser.xml_to_dict(device.running_xml())
        self.assertIsNone(parser.resolve(config, "interfaces/interface[name=Loopback100]"))
        self.assertEqual(parser.resolve(
            config, "interfaces/interface[name=TenGigabitEthernet1/0/1]/description"), "Access port")

    def test_delete_missing_entry_fails(self):
        device = MockSession(read(SAMPLE))
        with self.assertRaises(ValueError):
            device.edit(changes.build_loopback("Loopback999", delete=True).payload)


class LiveNetconfTests(unittest.TestCase):
    def test_edit_running_on_writable_running(self):
        session = mock.MagicMock(server_capabilities=["urn:ietf:params:netconf:base:1.1"])
        netconf_client.edit_running(session, "<config/>")
        session.edit_config.assert_called_once_with(target="running", config="<config/>")
        session.commit.assert_not_called()

    def test_edit_uses_candidate_when_advertised(self):
        session = mock.MagicMock(
            server_capabilities=["urn:ietf:params:netconf:capability:candidate:1.0"])
        netconf_client.edit_running(session, "<config/>")
        session.edit_config.assert_called_once_with(target="candidate", config="<config/>")
        session.commit.assert_called_once()

    def test_edit_error_wrapped(self):
        session = mock.MagicMock(server_capabilities=[])
        session.edit_config.side_effect = RuntimeError("rpc-error: invalid-value")
        with self.assertRaises(netconf_client.NetconfError):
            netconf_client.edit_running(session, "<config/>")

    def test_open_session_without_ncclient(self):
        with mock.patch.dict(sys.modules, {"ncclient": None}):
            with self.assertRaises(netconf_client.NetconfError):
                netconf_client.open_session("10.0.0.1", 830, "u", "p")

    def test_open_session_passes_iosxe_params(self):
        connect = mock.MagicMock()
        package = types.ModuleType("ncclient")
        package.manager = types.SimpleNamespace(connect=connect)
        with mock.patch.dict(sys.modules, {"ncclient": package}):
            netconf_client.open_session("10.0.0.1", 830, "u", "p")
        self.assertEqual(connect.call_args.kwargs["device_params"], {"name": "iosxe"})


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def run_change(self, *args, token="", room=""):
        argv = ["--baseline", BASELINE, "--output", self.out, *args]
        cfg = Settings("host", 830, "u", "p", token, room)
        with mock.patch("auditor.change.load_settings", return_value=cfg), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            code = change.run(argv)
        return code, out.getvalue()

    def test_mock_run_verifies_all_changes_and_writes_snapshots(self):
        code, out = self.run_change("--request", REQUEST, "--mock", SAMPLE, "--no-alert")
        self.assertEqual(code, 0)
        for n in range(1, 6):
            self.assertIn(f"STEP {n}/5", out)
        self.assertIn("+          <ip>10.100.100.1</ip>", out)
        self.assertIn("PASS 8 / FAIL 0", out)
        names = os.listdir(self.out)
        self.assertEqual(sum(n.endswith(("_before.xml", "_after.xml")) for n in names), 2)
        report = json.loads(read(os.path.join(self.out, next(n for n in names if n.endswith(".json")))))
        self.assertTrue(all(c["verified"] for c in report["changes"]))

    def test_failed_edit_exits_one(self):
        code, out = self.run_change("--request", REVERT, "--mock", SAMPLE, "--no-alert")
        self.assertEqual(code, 1)  # Loopback100 does not exist yet, so the delete fails
        self.assertIn("FAILED", out)

    def test_webex_notification_sent(self):
        with mock.patch("auditor.webex_notifier.send_message", return_value="msg1") as send:
            code, out = self.run_change("--request", REQUEST, "--mock", SAMPLE,
                                        token="t", room="r")
        self.assertEqual(code, 0)
        markdown = send.call_args.args[2]
        self.assertIn("INC-1042", markdown)
        self.assertIn("3 / 3", markdown)
        self.assertIn("message msg1", out)

    def test_dry_run_changes_nothing(self):
        code, out = self.run_change("--request", REQUEST, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("<description>ACME Corp - Floor 3 - Desk 12</description>", out)
        self.assertEqual(os.listdir(self.out), [])

    def test_bad_request_exits_two(self):
        code, _ = self.run_change("--request", "missing.yaml", "--mock", SAMPLE)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
