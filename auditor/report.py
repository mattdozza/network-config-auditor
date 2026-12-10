"""Console output and JSON report files."""

import json
import os
from datetime import datetime, timezone


def print_running_config(summary):
    print("=" * 64)
    print(f" Running-config of {summary['hostname'] or '<unknown host>'}")
    print("=" * 64)
    print(f" Banner      : {(summary['banner'] or '-').strip()}")
    print(f" NTP servers : {', '.join(filter(None, summary['ntp_servers'])) or '-'}")
    print(f" DNS servers : {', '.join(summary['dns_servers']) or '-'}")
    print(" Interfaces  :")
    for intf in summary["interfaces"]:
        state = "up  " if str(intf["enabled"]).lower() == "true" else "down"
        print(f"   [{state}] {intf['name']:<20} {intf['ipv4'] or '':<16} "
              f"{intf['description'] or '(no description)'}")
    print()


def print_compliance_table(results):
    """Expected vs. Actual for every baseline rule."""
    print(f" {'RULE':<9}{'RESULT':<8}{'PARAMETER':<44}")
    print(" " + "-" * 96)
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        print(f" {r.rule_id:<9}{status:<8}{r.description[:44]:<44}")
        print(f" {'':<17}expected: {r.expected[:70]}")
        print(f" {'':<17}actual:   {r.actual[:70]}")
    print()


def print_discrepancies(discrepancies):
    if not discrepancies:
        print("COMPLIANT: running-config matches the golden configuration.")
        return
    counts = {}
    for d in discrepancies:
        counts[d.severity] = counts.get(d.severity, 0) + 1
    detail = ", ".join(f"{n} {sev}" for sev, n in counts.items())
    print(f"NON-COMPLIANT: {len(discrepancies)} discrepancies ({detail})")


def write_report(out_dir, hostname, baseline_name, discrepancies, raw_xml):
    """Save a JSON report plus the raw running-config snapshot. Returns the JSON path."""
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = os.path.join(out_dir, f"{hostname or 'device'}_{stamp}")
    with open(base + "_running.xml", "w", encoding="utf-8") as handle:
        handle.write(raw_xml)
    report = {
        "hostname": hostname,
        "baseline": baseline_name,
        "timestamp": stamp,
        "compliant": not discrepancies,
        "discrepancy_count": len(discrepancies),
        "discrepancies": [d.to_dict() for d in discrepancies],
    }
    with open(base + "_audit.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    return base + "_audit.json"
