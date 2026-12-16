import os
import unittest

from auditor import parser

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")


def load(name):
    with open(os.path.join(SAMPLES, name), encoding="utf-8") as handle:
        return parser.xml_to_dict(handle.read())


class XmlToDictTests(unittest.TestCase):
    def setUp(self):
        self.config = load("running_config_drifted.xml")

    def test_data_wrapper_is_removed_and_namespaces_stripped(self):
        self.assertIn("native", self.config)
        self.assertIn("interfaces", self.config)

    def test_leaf_value(self):
        self.assertEqual(parser.resolve(self.config, "native/hostname"), "MNL-SW-01")

    def test_nested_leaf_across_augmenting_namespace(self):
        path = "interfaces/interface[name=Loopback0]/ipv4/address/ip"
        self.assertEqual(parser.resolve(self.config, path), "10.255.255.1")

    def test_repeated_elements_become_a_list(self):
        self.assertEqual(len(parser.list_entries(self.config, "interfaces/interface")), 3)

    def test_presence_container_resolves_to_empty_string(self):
        config = parser.xml_to_dict("<data><service><password-encryption/></service></data>")
        self.assertEqual(parser.resolve(config, "service/password-encryption"), "")


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.config = load("running_config_drifted.xml")

    def test_list_key_selector(self):
        path = "interfaces/interface[name=GigabitEthernet2]/enabled"
        self.assertEqual(parser.resolve(self.config, path), "false")

    def test_list_key_containing_slash(self):
        # Switch interface names contain slashes (GigabitEthernet0/0, TenGigabitEthernet1/0/1).
        path = "interfaces/interface[name=GigabitEthernet0/0]/enabled"
        self.assertEqual(parser.resolve(self.config, path), "true")

    def test_missing_path_returns_none(self):
        self.assertIsNone(parser.resolve(self.config, "native/logging/host"))

    def test_missing_list_key_returns_none(self):
        self.assertIsNone(parser.resolve(self.config, "interfaces/interface[name=Gi9]/enabled"))

    def test_invalid_step_raises(self):
        with self.assertRaises(ValueError):
            parser.resolve(self.config, "native/bad step!")


class SummarizeTests(unittest.TestCase):
    def test_summary_fields(self):
        summary = parser.summarize(load("running_config_compliant.xml"))
        self.assertEqual(summary["hostname"], "MNL-SW-01")
        self.assertEqual(summary["ntp_servers"], ["10.10.20.1", "10.10.20.2"])
        self.assertEqual(summary["dns_servers"], ["8.8.8.8", "8.8.4.4"])
        self.assertIn("Authorized access only", summary["banner"])
        self.assertEqual([i["name"] for i in summary["interfaces"]],
                         ["GigabitEthernet0/0", "Loopback0", "TenGigabitEthernet1/0/1"])
        self.assertEqual(summary["interfaces"][1]["ipv4"], "10.255.255.1")


if __name__ == "__main__":
    unittest.main()
