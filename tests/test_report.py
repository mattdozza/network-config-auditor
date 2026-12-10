import glob
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from auditor import report
from auditor.comparator import Discrepancy, RuleResult

RAW_XML = "<data><native><hostname>MNL-RTR-01</hostname></native></data>"


def drift():
    return [Discrepancy("SYS-003", "Approved NTP servers are configured",
                        "native/ntp/server/server-list", "10.10.20.2", "<not configured>", "high")]


class WriteReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out_dir = os.path.join(self.tmp.name, "output")  # does not exist yet

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, discrepancies):
        path = report.write_report(self.out_dir, "MNL-RTR-01", "Baseline v1", discrepancies, RAW_XML)
        with open(path, encoding="utf-8") as handle:
            return path, json.load(handle)

    def test_creates_json_and_xml_files(self):
        path, _ = self.write([])
        self.assertTrue(path.endswith("_audit.json"))
        self.assertTrue(os.path.isfile(path))
        snapshots = glob.glob(os.path.join(self.out_dir, "MNL-RTR-01_*_running.xml"))
        self.assertEqual(len(snapshots), 1)
        with open(snapshots[0], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), RAW_XML)

    def test_compliant_true_when_no_discrepancies(self):
        _, data = self.write([])
        self.assertIs(data["compliant"], True)
        self.assertEqual(data["discrepancy_count"], 0)
        self.assertEqual(data["discrepancies"], [])

    def test_compliant_false_when_drift_found(self):
        _, data = self.write(drift())
        self.assertIs(data["compliant"], False)
        self.assertEqual(data["discrepancy_count"], 1)
        self.assertEqual(data["discrepancies"][0]["rule_id"], "SYS-003")
        self.assertEqual(data["discrepancies"][0]["severity"], "high")

    def test_report_records_host_and_baseline(self):
        _, data = self.write([])
        self.assertEqual(data["hostname"], "MNL-RTR-01")
        self.assertEqual(data["baseline"], "Baseline v1")
        self.assertRegex(data["timestamp"], r"^\d{8}T\d{6}Z$")

    def test_unknown_hostname_uses_device_prefix(self):
        path = report.write_report(self.out_dir, None, "Baseline v1", [], RAW_XML)
        self.assertTrue(os.path.basename(path).startswith("device_"))


class PrintTests(unittest.TestCase):
    def capture(self, func, *args):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            func(*args)
        return buffer.getvalue()

    def test_table_prints_pass_and_fail(self):
        results = [
            RuleResult("SYS-001", "Hostname is set", "MNL-RTR-01", "MNL-RTR-01", "low", True),
            RuleResult("SYS-003", "NTP servers", "10.10.20.2", "<not configured>", "high", False),
        ]
        out = self.capture(report.print_compliance_table, results)
        pass_line = next(line for line in out.splitlines() if "SYS-001" in line)
        fail_line = next(line for line in out.splitlines() if "SYS-003" in line)
        self.assertIn("PASS", pass_line)
        self.assertIn("FAIL", fail_line)
        self.assertIn("expected: 10.10.20.2", out)
        self.assertIn("actual:   <not configured>", out)

    def test_discrepancy_summary(self):
        self.assertIn("COMPLIANT", self.capture(report.print_discrepancies, []))
        out = self.capture(report.print_discrepancies, drift())
        self.assertIn("NON-COMPLIANT: 1 discrepancies (1 high)", out)


if __name__ == "__main__":
    unittest.main()
