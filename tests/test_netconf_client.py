import unittest
from unittest import mock

from auditor import netconf_client


class FetchRunningConfigTests(unittest.TestCase):
    @mock.patch("auditor.netconf_client.manager.connect")
    def test_get_config_on_running_with_subtree_filter(self, connect):
        session = connect.return_value.__enter__.return_value
        session.get_config.return_value.data_xml = "<data/>"

        xml = netconf_client.fetch_running_config("10.0.0.1", 830, "admin", "pw")

        self.assertEqual(xml, "<data/>")
        kwargs = connect.call_args.kwargs
        self.assertEqual((kwargs["host"], kwargs["port"]), ("10.0.0.1", 830))
        self.assertEqual(kwargs["device_params"], {"name": "iosxe"})
        get_kwargs = session.get_config.call_args.kwargs
        self.assertEqual(get_kwargs["source"], "running")
        self.assertIn("Cisco-IOS-XE-native", get_kwargs["filter"])
        self.assertIn("ietf-interfaces", get_kwargs["filter"])

    @mock.patch("auditor.netconf_client.manager.connect", side_effect=OSError("timed out"))
    def test_connection_failure_wrapped(self, _connect):
        with self.assertRaises(netconf_client.NetconfError) as ctx:
            netconf_client.fetch_running_config("10.0.0.1", 830, "admin", "pw")
        self.assertIn("timed out", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
