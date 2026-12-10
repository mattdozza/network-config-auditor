"""Command-line entry point: python -m auditor [options]

Exit codes: 0 = compliant, 1 = discrepancies found, 2 = error.
"""

import argparse
import sys

from auditor import comparator, parser, report, webex_notifier
from auditor.config import load_settings
from auditor.netconf_client import NetconfError, fetch_running_config


def build_arg_parser():
    p = argparse.ArgumentParser(
        prog="auditor",
        description="Audit a device's running-config against a YANG baseline via NETCONF.",
    )
    p.add_argument("--baseline", default="baselines/iosxe_baseline.yaml",
                   help="YAML baseline of YANG-path rules")
    p.add_argument("--mock", metavar="XML_FILE",
                   help="read the running-config from a saved XML file instead of a device")
    p.add_argument("--no-alert", action="store_true", help="do not post to Webex Teams")
    p.add_argument("--output", default="output", help="folder for JSON reports and snapshots")
    p.add_argument("--quiet", action="store_true", help="skip printing the running-config")
    return p


def run(argv=None):
    args = build_arg_parser().parse_args(argv)
    settings = load_settings()

    try:
        baseline = comparator.load_baseline(args.baseline)
        if args.mock:
            with open(args.mock, encoding="utf-8") as handle:
                raw_xml = handle.read()
            print(f"[mock] Loaded running-config from {args.mock}")
        else:
            print(f"[netconf] Connecting to {settings.device_host}:{settings.device_port} ...")
            raw_xml = fetch_running_config(
                settings.device_host, settings.device_port,
                settings.device_username, settings.device_password,
            )
            print("[netconf] Running-config retrieved.")
    except (comparator.BaselineError, NetconfError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    config = parser.xml_to_dict(raw_xml)
    summary = parser.summarize(config)
    if not args.quiet:
        report.print_running_config(summary)

    baseline_name = baseline.get("name", args.baseline)
    results = comparator.audit(config, baseline)
    report.print_compliance_table(results)
    discrepancies = comparator.compare(config, baseline)
    report.print_discrepancies(discrepancies)
    path = report.write_report(args.output, summary["hostname"], baseline_name,
                               discrepancies, raw_xml)
    print(f"Report saved to {path}")

    if discrepancies and not args.no_alert:
        if settings.webex_enabled:
            try:
                markdown = webex_notifier.build_alert(
                    summary["hostname"], discrepancies, baseline_name, results)
                msg_id = webex_notifier.send_message(
                    settings.webex_token, settings.webex_room_id, markdown)
                print(f"[webex] Alert sent to Level 1 Support (message {msg_id}).")
            except (webex_notifier.WebexError, OSError) as exc:
                print(f"[webex] Alert FAILED: {exc}", file=sys.stderr)
        else:
            print("[webex] WEBEX_BOT_TOKEN / WEBEX_ROOM_ID not set; alert skipped.")

    return 1 if discrepancies else 0


def main():
    sys.exit(run())


if __name__ == "__main__":
    main()
