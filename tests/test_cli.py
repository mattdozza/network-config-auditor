import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from auditor import cli
from auditor.config import Settings

ROOT = os.path.join(os.path.dirname(__file__), "..")
BASELINE = os.path.join(ROOT, "baselines", "iosxe_baseline.yaml")


def settings(token="", room=""):
    return Settings("host", 830, "u", "p", token, room)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def run_cli(self, *args, token="", room=""):
        argv = ["--baseline", BASELINE, "--output", self.out, "--quiet", *args]
        with mock.patch("auditor.cli.load_settings", return_value=settings(token, room)), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            code = cli.run(argv)
        return code, out.getvalue()

    def test_compliant_mock_exits_zero_and_writes_report(self):
        code, _ = self.run_cli("--mock", os.path.join(ROOT, "samples", "running_config_compliant.xml"))
        self.assertEqual(code, 0)
        reports = [f for f in os.listdir(self.out) if f.endswith("_audit.json")]
        with open(os.path.join(self.out, reports[0]), encoding="utf-8") as handle:
            self.assertTrue(json.load(handle)["compliant"])

    @mock.patch("auditor.cli.webex_notifier.send_message", return_value="msg-1")
    def test_drift_exits_one_and_alerts_webex(self, send):
        code, output = self.run_cli(
            "--mock", os.path.join(ROOT, "samples", "running_config_drifted.xml"),
            token="T", room="R")
        self.assertEqual(code, 1)
        send.assert_called_once()
        self.assertIn("Alert sent", output)

    @mock.patch("auditor.cli.webex_notifier.send_message")
    def test_no_alert_flag_skips_webex(self, send):
        self.run_cli("--mock", os.path.join(ROOT, "samples", "running_config_drifted.xml"),
                     "--no-alert", token="T", room="R")
        send.assert_not_called()

    @mock.patch("auditor.cli.fetch_running_config")
    def test_netconf_error_exits_two(self, fetch):
        from auditor.netconf_client import NetconfError
        fetch.side_effect = NetconfError("unreachable")
        code, _ = self.run_cli()
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
