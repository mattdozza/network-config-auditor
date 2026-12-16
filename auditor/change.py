"""L1 change workflow: python -m auditor.change [options]

Lets a Level 1 Support Engineer apply a pre-approved change request to a device:

  1. Verify the current running-config     (NETCONF <get-config>)
  2. Make the changes                      (NETCONF <edit-config>, YANG payloads)
  3. Verify each change                    (<get-config> again, check each YANG leaf)
  4. Verify the new running-config         (summary, before/after diff, baseline audit)
  5. Notify the L1/L2 Webex Teams space    (Webex REST API)

Exit codes: 0 = every change verified, 1 = a change failed or did not verify, 2 = error.
"""

import argparse
import difflib
import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from auditor import changes, comparator, netconf_client, parser, report, webex_notifier
from auditor.config import load_settings
from auditor.mock_device import MockSession
from auditor.netconf_client import NetconfError


class LiveDevice:
    """Adapts an ncclient session to the interface MockSession offers."""

    def __init__(self, session):
        self.session = session

    def running_xml(self):
        return netconf_client.get_running(self.session)

    def edit(self, payload):
        netconf_client.edit_running(self.session, payload)

    def save(self):
        netconf_client.save_config(self.session)


def build_arg_parser():
    p = argparse.ArgumentParser(
        prog="auditor.change",
        description="Apply an L1 change request to a device with NETCONF/YANG and notify Webex.",
    )
    p.add_argument("--request", default="changes/l1_request.yaml",
                   help="YAML change request (default changes/l1_request.yaml)")
    p.add_argument("--baseline", default="baselines/iosxe_baseline.yaml",
                   help="baseline used for the after-change compliance check")
    p.add_argument("--mock", metavar="XML_FILE",
                   help="apply the changes to a saved running-config instead of a device")
    p.add_argument("--dry-run", action="store_true",
                   help="print the NETCONF payloads and stop; nothing is changed")
    p.add_argument("--save", action="store_true",
                   help="copy running-config to startup-config after verifying")
    p.add_argument("--no-alert", action="store_true", help="do not post to Webex Teams")
    p.add_argument("--output", default="output", help="folder for snapshots and the change report")
    return p


def pretty_xml(xml_text):
    """Indented XML with the namespace URIs left out of the tags, for reading and diffing."""
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    lines = []

    def walk(elem, depth):
        tag = elem.tag.split("}")[-1]
        pad = "  " * depth
        text = (elem.text or "").strip()
        if len(elem) == 0:
            lines.append(f"{pad}<{tag}>{text}</{tag}>" if text else f"{pad}<{tag}/>")
            return
        lines.append(f"{pad}<{tag}>")
        for child in elem:
            walk(child, depth + 1)
        lines.append(f"{pad}</{tag}>")

    walk(root, 0)
    return "\n".join(lines)


def config_diff(before_xml, after_xml):
    return list(difflib.unified_diff(
        pretty_xml(before_xml).splitlines(), pretty_xml(after_xml).splitlines(),
        "running-config (before)", "running-config (after)", lineterm="", n=2))


def step(n, title):
    print()
    print(f"### STEP {n}/5  {title}")
    print()


def build_notification(hostname, request, outcomes, audit_results=None, saved=False, when=None):
    """Webex markdown announcing the change to the L1 and L2 engineers."""
    when = when or datetime.now(timezone.utc)
    verified = sum(1 for o in outcomes if o["verified"])
    ok = verified == len(request.changes)
    head = "✅ Configuration change completed" if ok else "⚠️ Configuration change needs L2 review"
    lines = [
        f"### {head} on **{hostname}**",
        f"Ticket: **{request.ticket}** · Requested by: {request.requested_by}  ",
        f"Time: {when.strftime('%Y-%m-%d %H:%M:%S %Z').strip()}  ",
        f"Changes verified: **{verified} / {len(request.changes)}**"
        + (" · saved to startup-config" if saved else ""),
        "",
    ]
    for i, o in enumerate(outcomes, 1):
        mark = "✅" if o["verified"] else "❌"
        lines.append(f"{i}. {mark} {o['title']} — `{o['model']}`")
        if not o["verified"]:
            lines.append(f"   found: `{o['found']}`{' · error: ' + o['error'] if o['error'] else ''}")
    if audit_results is not None:
        passed = sum(1 for r in audit_results if r.passed)
        lines += ["", f"Baseline audit after change: **PASS {passed} / FAIL {len(audit_results) - passed}**"]
    lines += ["", "_No action needed._" if ok else "_L2: please review the failed change(s)._"]
    return "\n".join(lines)


def run(argv=None):
    args = build_arg_parser().parse_args(argv)
    settings = load_settings()

    try:
        request = changes.load_request(args.request)
    except changes.ChangeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"Change request {request.ticket} from {request.requested_by}: "
          f"{len(request.changes)} change(s)")
    if args.dry_run:
        for i, c in enumerate(request.changes, 1):
            print(f"\n[{i}] {c.title}  ({c.model})\n{pretty_xml(c.payload)}")
        print("\nDry run: nothing was sent to the device.")
        return 0

    try:
        if args.mock:
            with open(args.mock, encoding="utf-8") as handle:
                device = MockSession(handle.read())
            print(f"[mock] Using the saved running-config {args.mock} as the device")
            return _workflow(args, settings, request, device)
        print(f"[netconf] Connecting to {settings.device_host}:{settings.device_port} ...")
        with netconf_client.open_session(settings.device_host, settings.device_port,
                                         settings.device_username,
                                         settings.device_password) as session:
            return _workflow(args, settings, request, LiveDevice(session))
    except (NetconfError, OSError, ET.ParseError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _workflow(args, settings, request, device):
    # 1. Verify the current running-config
    step(1, "Verify the current running-config")
    before_xml = device.running_xml()
    before = parser.xml_to_dict(before_xml)
    hostname = parser.resolve(before, "native/hostname") or "device"
    report.print_running_config(parser.summarize(before))

    # 2. Make the changes
    step(2, "Apply the changes with NETCONF <edit-config>")
    errors = {}
    for i, c in enumerate(request.changes, 1):
        try:
            device.edit(c.payload)
            print(f" [{i}/{len(request.changes)}] OK     {c.title}  ({c.model})")
        except (NetconfError, ValueError) as exc:
            errors[i] = str(exc)
            print(f" [{i}/{len(request.changes)}] FAILED {c.title}: {exc}")
            print("        Remaining changes skipped.")
            break

    # 3. Verify each change
    step(3, "Verify the changes")
    after_xml = device.running_xml()
    after = parser.xml_to_dict(after_xml)
    outcomes = []
    for i, c in enumerate(request.changes, 1):
        passed, found = changes.verify(c, after)
        passed = passed and i not in errors
        outcomes.append({**c.to_dict(), "verified": passed, "found": found,
                         "error": errors.get(i, "")})
        print(f" {'PASS' if passed else 'FAIL'}  {c.title}")
        print(f"       found: {found}")
    all_ok = all(o["verified"] for o in outcomes)

    # 4. Verify the new running-config
    step(4, "Verify the new running-config")
    report.print_running_config(parser.summarize(after))
    print(" Changes in the running-config (unified diff):")
    for line in config_diff(before_xml, after_xml) or [" (no differences)"]:
        print(f"   {line}")
    print()
    audit_results = None
    try:
        audit_results = comparator.audit(after, comparator.load_baseline(args.baseline))
        passed = sum(1 for r in audit_results if r.passed)
        print(f" Baseline audit after change: PASS {passed} / FAIL {len(audit_results) - passed}")
    except comparator.BaselineError as exc:
        print(f" Baseline audit skipped: {exc}")
    saved = False
    if args.save and all_ok:
        device.save()
        saved = True
        print(" Running-config copied to startup-config.")

    path = _write_report(args.output, hostname, request, outcomes, before_xml, after_xml, saved)
    print(f" Change report saved to {path}")

    # 5. Notify Webex Teams
    step(5, "Notify the Webex Teams space")
    markdown = build_notification(hostname, request, outcomes, audit_results, saved)
    print(markdown)
    print()
    if args.no_alert:
        print("[webex] --no-alert given; message not sent.")
    elif not settings.webex_enabled:
        print("[webex] WEBEX_BOT_TOKEN / WEBEX_ROOM_ID not set; message not sent.")
    else:
        try:
            msg_id = webex_notifier.send_message(settings.webex_token, settings.webex_room_id,
                                                 markdown)
            print(f"[webex] Notification sent to the support space (message {msg_id}).")
        except (webex_notifier.WebexError, OSError) as exc:
            print(f"[webex] Notification FAILED: {exc}", file=sys.stderr)

    return 0 if all_ok else 1


def _write_report(out_dir, hostname, request, outcomes, before_xml, after_xml, saved):
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = os.path.join(out_dir, f"{hostname}_{request.ticket}_{stamp}")
    for suffix, xml_text in (("_before.xml", before_xml), ("_after.xml", after_xml)):
        with open(base + suffix, "w", encoding="utf-8") as handle:
            handle.write(xml_text)
    with open(base + "_change.json", "w", encoding="utf-8") as handle:
        json.dump({"hostname": hostname, "ticket": request.ticket,
                   "requested_by": request.requested_by, "timestamp": stamp,
                   "saved_to_startup": saved, "changes": outcomes}, handle, indent=2)
    return base + "_change.json"


def main():
    # Windows consoles (cp1252) cannot print the emoji in the Webex message.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(run())


if __name__ == "__main__":
    main()
