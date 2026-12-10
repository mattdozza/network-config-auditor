"""Compare a parsed running-config against a YANG-path baseline (the "golden config")."""

import re
from dataclasses import asdict, dataclass

import yaml

from auditor.parser import list_entries, resolve

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SUPPORTED_CHECKS = {
    "equals", "not_equals", "contains", "matches", "present", "absent", "list_contains", "each_has",
}


@dataclass
class Discrepancy:
    rule_id: str
    description: str
    path: str
    expected: str
    actual: str
    severity: str

    def to_dict(self):
        return asdict(self)


@dataclass
class RuleResult:
    """One row of the compliance table: a baseline rule and whether it passed."""
    rule_id: str
    description: str
    expected: str
    actual: str
    severity: str
    passed: bool


class BaselineError(Exception):
    """Raised when the baseline file is malformed."""


def load_baseline(path):
    with open(path, encoding="utf-8") as handle:
        baseline = yaml.safe_load(handle)
    validate_baseline(baseline)
    return baseline


def validate_baseline(baseline):
    if not isinstance(baseline, dict) or not isinstance(baseline.get("rules"), list):
        raise BaselineError("Baseline must be a mapping with a 'rules' list")
    seen = set()
    for rule in baseline["rules"]:
        for field in ("id", "path", "check"):
            if field not in rule:
                raise BaselineError(f"Rule {rule!r} is missing '{field}'")
        if rule["check"] not in SUPPORTED_CHECKS:
            raise BaselineError(f"Rule {rule['id']}: unknown check '{rule['check']}'")
        if rule["id"] in seen:
            raise BaselineError(f"Duplicate rule id {rule['id']}")
        seen.add(rule["id"])


def _show(value):
    if value is None:
        return "<not configured>"
    if value == "" or isinstance(value, (dict, list)):
        return "<present>"
    return str(value)


def _check_rule(config, rule):
    """Yield a Discrepancy for every way the config breaks one rule."""
    check, path = rule["check"], rule["path"]
    expected = rule.get("expected")
    severity = rule.get("severity", "medium").lower()
    desc = rule.get("description", rule["id"])

    def found(actual, exp=expected, where=path):
        return Discrepancy(rule["id"], desc, where, _show(exp), _show(actual), severity)

    if check == "each_has":
        field = rule["field"]
        for entry in list_entries(config, path):
            name = entry.get("name", "?") if isinstance(entry, dict) else "?"
            actual = entry.get(field) if isinstance(entry, dict) else None
            ok = actual not in (None, "") if expected is None else str(actual) == str(expected)
            if not ok:
                where = f"{path}[name={name}]/{field}"
                yield found(actual, expected if expected is not None else "<any value>", where)
        return

    if check == "list_contains":
        field = rule.get("field")
        values = _list_values(config, path, field)
        wanted = expected if isinstance(expected, list) else [expected]
        for item in wanted:
            if str(item) not in values:
                yield found(", ".join(values) or None, item)
        return

    actual = resolve(config, path)
    if check == "present" and actual is None:
        yield found(None, "<present>")
    elif check == "absent" and actual is not None:
        yield found(actual, "<not configured>")
    elif check == "equals" and (actual is None or str(actual) != str(expected)):
        yield found(actual)
    elif check == "contains" and (actual is None or str(expected) not in str(actual)):
        yield found(actual, f"text containing '{expected}'")
    elif check == "not_equals" and actual is not None and str(actual) == str(expected):
        yield found(actual, f"anything except {expected}")
    elif check == "matches" and (actual is None or not re.fullmatch(str(expected), str(actual))):
        yield found(actual, f"/{expected}/")


def _list_values(config, path, field):
    return [
        str(e.get(field)) if field and isinstance(e, dict) else str(e)
        for e in list_entries(config, path)
    ]


def _expected_text(rule):
    check, expected = rule["check"], rule.get("expected")
    if check == "each_has":
        return f"every entry sets {rule['field']}"
    if check == "present":
        return "<present>"
    if check == "absent":
        return "<not configured>"
    if check == "contains":
        return f"contains '{expected}'"
    if check == "not_equals":
        return f"not {expected}"
    if isinstance(expected, list):
        return ", ".join(str(e) for e in expected)
    return _show(expected)


def _actual_text(config, rule):
    check, path = rule["check"], rule["path"]
    if check == "each_has":
        entries = list_entries(config, path)
        missing = [e.get("name", "?") for e in entries
                   if isinstance(e, dict) and e.get(rule["field"]) in (None, "")]
        return f"missing on {', '.join(missing)}" if missing else f"set on all {len(entries)}"
    if check == "list_contains":
        return ", ".join(_list_values(config, path, rule.get("field"))) or _show(None)
    return _show(resolve(config, path))


def audit(config, baseline):
    """Return one RuleResult per baseline rule, in baseline order (the compliance table)."""
    results = []
    for rule in baseline["rules"]:
        failed = list(_check_rule(config, rule))
        results.append(RuleResult(
            rule["id"], rule.get("description", rule["id"]), _expected_text(rule),
            _actual_text(config, rule), rule.get("severity", "medium").lower(), not failed,
        ))
    return results


def compare(config, baseline):
    """Return all discrepancies, most severe first."""
    results = []
    for rule in baseline["rules"]:
        results.extend(_check_rule(config, rule))
    results.sort(key=lambda d: (SEVERITY_ORDER.get(d.severity, 9), d.rule_id))
    return results
