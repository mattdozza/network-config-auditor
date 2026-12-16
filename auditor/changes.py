"""Change requests: turn an L1 ticket into YANG-modeled NETCONF <edit-config> payloads.

Supported change types and the YANG models they write to:

    interface_description  ietf-interfaces (RFC 8343)          interface/description
    loopback               ietf-interfaces + ietf-ip (RFC 8344) interface + ipv4/address
    banner                 Cisco-IOS-XE-native                  native/banner/motd/banner

A request file (YAML) lists the changes in the order they are applied:

    ticket: INC-1042
    requested_by: L1 SE
    changes:
      - type: interface_description
        interface: TenGigabitEthernet1/0/1
        description: ACME Corp - Floor 3 - Desk 12
"""

import ipaddress
import re
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

import yaml

from auditor import parser

NC_NS = "urn:ietf:params:xml:ns:netconf:base:1.0"
IF_NS = "urn:ietf:params:xml:ns:yang:ietf-interfaces"
IP_NS = "urn:ietf:params:xml:ns:yang:ietf-ip"
IANA_NS = "urn:ietf:params:xml:ns:yang:iana-if-type"
NATIVE_NS = "http://cisco.com/ns/yang/Cisco-IOS-XE-native"

# Interfaces an L1 engineer may never touch: losing them cuts off management access.
PROTECTED_INTERFACES = {"GigabitEthernet0/0", "Loopback0"}
MAX_DESCRIPTION = 200  # IOS XE limit for interface descriptions
_INTERFACE_NAME = re.compile(r"^[A-Za-z\-]+[0-9][0-9/.:]*$")
_IANA_TYPES = [  # (name prefix, iana-if-type identity)
    ("Loopback", "softwareLoopback"),
    ("Vlan", "l3ipvlan"),
    ("Port-channel", "ieee8023adLag"),
    ("Tunnel", "tunnel"),
]


class ChangeError(Exception):
    """Raised when a request file is invalid or asks for a forbidden change."""


@dataclass
class Change:
    type: str
    params: dict
    title: str = ""
    model: str = ""
    payload: str = ""

    def to_dict(self):
        return {"type": self.type, "title": self.title, "model": self.model, **self.params}


@dataclass
class ChangeRequest:
    ticket: str
    requested_by: str
    changes: list = field(default_factory=list)


def iana_type(interface):
    for prefix, identity in _IANA_TYPES:
        if interface.startswith(prefix):
            return identity
    return "ethernetCsmacd"


def _config(inner):
    return f'<config xmlns="{NC_NS}">{inner}</config>'


def _check_interface(name, allow_protected=False):
    if not name or not _INTERFACE_NAME.match(str(name)):
        raise ChangeError(f"'{name}' is not a valid interface name")
    if not allow_protected and name in PROTECTED_INTERFACES:
        raise ChangeError(f"{name} is protected (management/router ID); escalate to L2")


def build_interface_description(interface, description):
    _check_interface(interface)
    description = str(description or "").strip()
    if not description or len(description) > MAX_DESCRIPTION:
        raise ChangeError(f"description must be 1-{MAX_DESCRIPTION} characters")
    payload = _config(
        f'<interfaces xmlns="{IF_NS}"><interface>'
        f"<name>{escape(interface)}</name>"
        f"<description>{escape(description)}</description>"
        f'<type xmlns:ianaift="{IANA_NS}">ianaift:{iana_type(interface)}</type>'
        f"</interface></interfaces>"
    )
    return Change("interface_description",
                  {"interface": interface, "description": description},
                  f"Set description of {interface} to \"{description}\"",
                  "ietf-interfaces", payload)


def build_loopback(interface, ip=None, netmask="255.255.255.255", description="", delete=False):
    if not str(interface).startswith("Loopback"):
        raise ChangeError(f"'{interface}' is not a Loopback interface")
    _check_interface(interface)
    if delete:
        payload = _config(
            f'<interfaces xmlns="{IF_NS}" xmlns:nc="{NC_NS}">'
            f'<interface nc:operation="delete"><name>{escape(interface)}</name></interface>'
            f"</interfaces>"
        )
        return Change("loopback", {"interface": interface, "delete": True},
                      f"Delete {interface}", "ietf-interfaces", payload)
    try:
        ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
    except ValueError as exc:
        raise ChangeError(f"invalid IPv4 address/netmask for {interface}: {exc}") from exc
    desc = f"<description>{escape(str(description))}</description>" if description else ""
    payload = _config(
        f'<interfaces xmlns="{IF_NS}"><interface>'
        f"<name>{escape(interface)}</name>{desc}"
        f'<type xmlns:ianaift="{IANA_NS}">ianaift:softwareLoopback</type>'
        f"<enabled>true</enabled>"
        f'<ipv4 xmlns="{IP_NS}"><address><ip>{ip}</ip><netmask>{netmask}</netmask></address></ipv4>'
        f"</interface></interfaces>"
    )
    return Change("loopback",
                  {"interface": interface, "ip": str(ip), "netmask": str(netmask),
                   "description": str(description)},
                  f"Create {interface} with {ip} {netmask}", "ietf-interfaces + ietf-ip", payload)


def build_banner(text):
    text = str(text or "").strip()
    if not text or "^" in text:
        raise ChangeError("banner text must be non-empty and must not contain '^'")
    payload = _config(
        f'<native xmlns="{NATIVE_NS}"><banner><motd>'
        f"<banner>{escape(text)}</banner>"
        f"</motd></banner></native>"
    )
    return Change("banner", {"text": text}, f"Set MOTD banner to \"{text}\"",
                  "Cisco-IOS-XE-native", payload)


def build_change(spec):
    if not isinstance(spec, dict) or "type" not in spec:
        raise ChangeError(f"each change needs a 'type': {spec!r}")
    kind = spec["type"]
    try:
        if kind == "interface_description":
            return build_interface_description(spec["interface"], spec["description"])
        if kind == "loopback":
            return build_loopback(spec["interface"], spec.get("ip"),
                                  spec.get("netmask", "255.255.255.255"),
                                  spec.get("description", ""), bool(spec.get("delete")))
        if kind == "banner":
            return build_banner(spec["text"])
    except KeyError as exc:
        raise ChangeError(f"change '{kind}' is missing the field {exc}") from exc
    raise ChangeError(f"unknown change type '{kind}'")


def load_request(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ChangeError(f"cannot read change request {path}: {exc}") from exc
    specs = data.get("changes") or []
    if not specs:
        raise ChangeError(f"{path} lists no changes")
    return ChangeRequest(str(data.get("ticket", "N/A")), str(data.get("requested_by", "L1 SE")),
                         [build_change(s) for s in specs])


def verify(change, config):
    """Check one change against a parsed running-config. Returns (passed, found)."""
    p = change.params
    intf = f"interfaces/interface[name={p.get('interface')}]"
    if change.type == "interface_description":
        found = parser.resolve(config, intf + "/description")
        return found == p["description"], found
    if change.type == "loopback":
        if p.get("delete"):
            found = parser.resolve(config, intf)
            return found is None, "absent" if found is None else "present"
        found = parser.resolve(config, intf + "/ipv4/address/ip")
        return found == p["ip"], found
    if change.type == "banner":
        found = parser.resolve(config, "native/banner/motd/banner")
        return found is not None and p["text"] in found, found
    return False, None
