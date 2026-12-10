"""Send audit alerts to a Webex Teams space through the Webex REST API."""

from datetime import datetime, timezone

import requests

WEBEX_MESSAGES_URL = "https://webexapis.com/v1/messages"
MAX_MARKDOWN = 7000  # Webex rejects messages longer than ~7439 bytes


class WebexError(Exception):
    """Raised when Webex returns a non-2xx response."""


def build_alert(hostname, discrepancies, baseline_name, results=None, audit_time=None):
    """Format discrepancies as Webex markdown for a Level 1 Support Engineer.

    results: the RuleResult list from comparator.audit(), used for the PASS/FAIL line.
    audit_time: when the audit ran (datetime); defaults to now, in UTC.
    """
    if audit_time is None:
        audit_time = datetime.now(timezone.utc)
    counts = {}
    for d in discrepancies:
        counts[d.severity] = counts.get(d.severity, 0) + 1
    summary = ", ".join(f"{n} {sev}" for sev, n in counts.items())

    lines = [
        f"### ⚠️ Configuration drift on **{hostname}**",
        f"Audit time: {audit_time.strftime('%Y-%m-%d %H:%M:%S %Z').strip()}  ",
        f"Baseline: *{baseline_name}* — **{len(discrepancies)} discrepancies** ({summary})  ",
    ]
    if results is not None:
        passed = sum(1 for r in results if r.passed)
        lines.append(f"Rules: **PASS {passed} / FAIL {len(results) - passed}**")
    lines.append("")
    for d in discrepancies:
        lines.append(
            f"- **[{d.severity.upper()}] {d.rule_id}** {d.description}  \n"
            f"  `{d.path}` expected `{d.expected}`, found `{d.actual}`"
        )
    lines += ["", "_Action: open a ticket and restore the baseline configuration._"]

    text = "\n".join(lines)
    if len(text) > MAX_MARKDOWN:
        text = text[: MAX_MARKDOWN - 40] + "\n\n_...truncated, see audit report._"
    return text


def send_message(token, room_id, markdown, timeout=15):
    """POST a markdown message to a Webex room. Returns the created message id."""
    response = requests.post(
        WEBEX_MESSAGES_URL,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"roomId": room_id, "markdown": markdown},
        timeout=timeout,
    )
    if not response.ok:
        raise WebexError(f"Webex API returned {response.status_code}: {response.text[:200]}")
    return response.json().get("id")
