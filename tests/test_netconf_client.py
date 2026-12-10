import sys
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from auditor import netconf_client


def fake_ncclient(connect):
    """Stand-in for the ncclient package, so these tests don't need ncclient or lxml."""
    package = types.ModuleType("ncclient")
    package.manager = types.SimpleNamespace(connect=connect)
    return mock.patch.dict(sys.modules, {"ncclient": package})


class FetchRunningConfigTests(unittest.TestCase):
    def test_get_config_on_running_with_subtree_filter(self):
        connect = mock.MagicMock()
        session = connect.return_value.__enter__.return_value
        session.get_config.return_value.data_xml = "<data/>"

        with fake_ncclient(connect):
            xml = netconf_client.fetch_running_config("10.0.0.1", 830, "admin", "pw")

        self.assertEqual(xml, "<data/>")
        kwargs = connect.call_args.kwargs
        self.assertEqual((kwargs["host"], kwargs["port"]), ("10.0.0.1", 830))
        self.assertEqual(kwargs["device_params"], {"name": "iosxe"})
        get_kwargs = session.get_config.call_args.kwargs
        self.assertEqual(get_kwargs["source"], "running")
        self.assertIn("Cisco-IOS-XE-native", get_kwargs["filter"])
        self.assertIn("ietf-interfaces", get_kwargs["filter"])

    def test_filter_is_in_netconf_base_namespace(self):
        # IOS XE 26 rejects an unqualified <filter> with "unknown-element".
        root = ET.fromstring(netconf_client.RUNNING_CONFIG_FILTER)
        self.assertEqual(root.tag, "{urn:ietf:params:xml:ns:netconf:base:1.0}filter")
        self.assertEqual(root.get("type"), "subtree")

    def test_connection_failure_wrapped(self):
        with fake_ncclient(mock.MagicMock(side_effect=OSError("timed out"))):
            with self.assertRaises(netconf_client.NetconfError) as ctx:
                netconf_client.fetch_running_config("10.0.0.1", 830, "admin", "pw")
        self.assertIn("timed out", str(ctx.exception))

    def test_missing_ncclient_wrapped(self):
        with mock.patch.dict(sys.modules, {"ncclient": None}):  # import fails
            with self.assertRaises(netconf_client.NetconfError):
                netconf_client.fetch_running_config("10.0.0.1", 830, "admin", "pw")


if __name__ == "__main__":
    unittest.main()
