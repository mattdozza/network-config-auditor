"""Turn YANG-modeled NETCONF XML into plain Python dicts and resolve YANG-style paths.

Path syntax (a simplified XPath over YANG node names, namespaces stripped):
    native/hostname
    native/ip/domain/name
    interfaces/interface[name=GigabitEthernet0/0]/enabled
"""

import re
import xml.etree.ElementTree as ET

_MISSING = object()
_STEP = re.compile(r"^(?P<name>[\w\-]+)(?:\[(?P<key>[\w\-]+)=(?P<value>[^\]]+)\])?$")


def _local(tag):
    """Drop the '{namespace}' prefix ElementTree puts on tags."""
    return tag.split("}", 1)[1] if "}" in tag else tag


def _element_to_value(elem):
    children = list(elem)
    if not children:
        # Leaf: its text. A presence container like <server/> becomes "" (exists).
        return (elem.text or "").strip()
    result = {}
    for child in children:
        name = _local(child.tag)
        value = _element_to_value(child)
        if name in result:  # repeated tag -> YANG list
            if not isinstance(result[name], list):
                result[name] = [result[name]]
            result[name].append(value)
        else:
            result[name] = value
    return result


def xml_to_dict(xml_text):
    """Parse a NETCONF <data> reply (or any XML) into nested dicts/lists/strings."""
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    value = _element_to_value(root)
    # The <data> wrapper carries no meaning for the baseline; unwrap it.
    if _local(root.tag) in ("data", "rpc-reply"):
        if isinstance(value, dict) and "data" in value:
            value = value["data"]
        return value if isinstance(value, dict) else {}
    return {_local(root.tag): value}


def _split_path(path):
    """Split on '/' except inside [key=value], since interface names contain slashes
    (e.g. interfaces/interface[name=GigabitEthernet0/0]/enabled)."""
    steps, current, depth = [], "", 0
    for ch in path.strip("/"):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "/" and depth == 0:
            steps.append(current)
            current = ""
        else:
            current += ch
    steps.append(current)
    return steps


def resolve(config, path):
    """Return the value at a YANG-style path, or None if it does not exist."""
    node = config
    for raw_step in _split_path(path):
        match = _STEP.match(raw_step)
        if not match:
            raise ValueError(f"Invalid path step '{raw_step}' in '{path}'")
        name, key, wanted = match.group("name", "key", "value")
        if not isinstance(node, dict) or name not in node:
            return None
        node = node[name]
        if key:
            entries = node if isinstance(node, list) else [node]
            node = next(
                (e for e in entries if isinstance(e, dict) and str(e.get(key)) == wanted),
                _MISSING,
            )
            if node is _MISSING:
                return None
    return node


def list_entries(config, path):
    """Return a YANG list at `path` as a Python list (empty if absent)."""
    value = resolve(config, path)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def summarize(config):
    """A short, human-readable view of the running-config for the CLI."""
    interfaces = list_entries(config, "interfaces/interface")
    return {
        "hostname": resolve(config, "native/hostname"),
        "banner": resolve(config, "native/banner/motd/banner"),
        # IOS XE 26.x uses name-server/no-vrf-ordered; 17.x used name-server/no-vrf.
        "dns_servers": [str(s) for s in (list_entries(config, "native/ip/name-server/no-vrf-ordered")
                                         or list_entries(config, "native/ip/name-server/no-vrf"))],
        "ntp_servers": [
            s.get("ip-address") if isinstance(s, dict) else s
            for s in list_entries(config, "native/ntp/server/server-list")
        ],
        "interfaces": [
            {
                "name": i.get("name"),
                "description": i.get("description", ""),
                "enabled": i.get("enabled", ""),
                "ipv4": resolve(i, "ipv4/address/ip") or "",
            }
            for i in interfaces
            if isinstance(i, dict)
        ],
    }
