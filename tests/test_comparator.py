import os
import unittest

from auditor import comparator, parser

ROOT = os.path.join(os.path.dirname(__file__), "..")
BASELINE = os.path.join(ROOT, "baselines", "iosxe_baseline.yaml")


def load_config(name):
    with open(os.path.join(ROOT, "samples", name), encoding="utf-8") as handle:
        return parser.xml_to_dict(handle.read())


def rule(**kwargs):
    base = {"id": "T-1", "description": "test", "severity": "medium"}
    base.update(kwargs)
    return {"rules": [base]}


class BaselineFileTests(unittest.TestCase):
    def test_shipped_baseline_is_valid(self):
        baseline = comparator.load_baseline(BASELINE)
        self.assertEqual(len(baseline["rules"]), 8)

    def test_unknown_check_rejected(self):
        with self.assertRaises(comparator.BaselineError):
            comparator.validate_baseline(rule(path="native/hostname", check="fuzzy"))

    def test_duplicate_ids_rejected(self):
        bad = {"rules": [{"id": "A", "path": "x", "check": "present"}] * 2}
        with self.assertRaises(comparator.BaselineError):
            comparator.validate_baseline(bad)

    def test_missing_rules_rejected(self):
        with self.assertRaises(comparator.BaselineError):
            comparator.validate_baseline({"name": "empty"})


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config("running_config_drifted.xml")

    def run_rule(self, **kwargs):
        return comparator.compare(self.config, rule(**kwargs))

    def test_equals_pass_and_fail(self):
        self.assertEqual(self.run_rule(path="native/hostname", check="equals", expected="MNL-SW-01"), [])
        result = self.run_rule(path="native/hostname", check="equals", expected="CEB-RTR-02")
        self.assertEqual(result[0].actual, "MNL-SW-01")

    def test_not_equals(self):
        path = "interfaces/interface[name=GigabitEthernet2]/enabled"
        self.assertEqual(len(self.run_rule(path=path, check="not_equals", expected="false")), 1)

    def test_contains(self):
        result = self.run_rule(path="native/banner/motd/banner", check="contains",
                               expected="Authorized access only")
        self.assertIn("Welcome to the lab", result[0].actual)

    def test_present_and_absent(self):
        missing = self.run_rule(path="native/logging/host", check="present")
        self.assertEqual(missing[0].actual, "<not configured>")
        self.assertEqual(len(self.run_rule(path="native/hostname", check="absent")), 1)

    def test_matches_regex(self):
        self.assertEqual(self.run_rule(path="native/hostname", check="matches",
                                       expected="[A-Z]{3}-(RTR|SW)-[0-9]{2}"), [])

    def test_list_contains_reports_each_missing_value(self):
        result = self.run_rule(path="native/ntp/server/server-list", check="list_contains",
                               field="ip-address", expected=["10.10.20.1", "10.10.20.2", "10.10.20.3"])
        self.assertEqual([d.expected for d in result], ["10.10.20.2", "10.10.20.3"])
        self.assertEqual(result[0].actual, "10.10.20.1, 192.168.1.100")

    def test_list_contains_leaf_list(self):
        self.assertEqual(self.run_rule(path="native/ip/name-server/no-vrf-ordered", check="list_contains",
                                       expected=["8.8.8.8", "8.8.4.4"]), [])

    def test_each_has_reports_each_offending_entry(self):
        result = self.run_rule(path="interfaces/interface", check="each_has", field="description")
        self.assertEqual(len(result), 1)
        self.assertIn("GigabitEthernet2", result[0].path)


class AuditTableTests(unittest.TestCase):
    def setUp(self):
        self.baseline = comparator.load_baseline(BASELINE)

    def test_one_row_per_rule_with_expected_and_actual(self):
        rows = comparator.audit(load_config("running_config_drifted.xml"), self.baseline)
        self.assertEqual([r.rule_id for r in rows], [r["id"] for r in self.baseline["rules"]])
        by_id = {r.rule_id: r for r in rows}
        self.assertFalse(by_id["SYS-003"].passed)
        self.assertEqual(by_id["SYS-003"].expected, "10.10.20.1, 10.10.20.2")
        self.assertTrue(by_id["SYS-001"].passed)
        self.assertEqual(by_id["SYS-001"].actual, "MNL-SW-01")
        self.assertEqual(by_id["INT-002"].actual, "missing on GigabitEthernet2")

    def test_compliant_config_passes_every_row(self):
        rows = comparator.audit(load_config("running_config_compliant.xml"), self.baseline)
        self.assertTrue(all(r.passed for r in rows))


class EndToEndCompareTests(unittest.TestCase):
    def setUp(self):
        self.baseline = comparator.load_baseline(BASELINE)

    def test_compliant_config_has_no_discrepancies(self):
        self.assertEqual(comparator.compare(load_config("running_config_compliant.xml"), self.baseline), [])

    def test_drifted_config_sorted_by_severity(self):
        result = comparator.compare(load_config("running_config_drifted.xml"), self.baseline)
        self.assertEqual({d.rule_id for d in result}, {"SYS-002", "SYS-003", "INT-002"})
        order = [comparator.SEVERITY_ORDER[d.severity] for d in result]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
