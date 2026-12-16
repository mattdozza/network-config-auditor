"""An in-memory stand-in for a NETCONF device, for offline demos, tests and CI.

It starts from a saved <data> reply and applies <edit-config> payloads to it with the
NETCONF "merge" rules (list entries are matched on their <name> key) and honours
nc:operation="delete". It only needs to be good enough for the change types in
auditor.changes.
"""

import copy
import xml.etree.ElementTree as ET

NC_NS = "urn:ietf:params:xml:ns:netconf:base:1.0"
_OPERATION = f"{{{NC_NS}}}operation"
_KEY = "name"


def _key_of(elem):
    for child in elem:
        if child.tag.split("}")[-1] == _KEY:
            return (child.text or "").strip()
    return None


def _find_match(parent, elem):
    key = _key_of(elem)
    for candidate in parent:
        if candidate.tag != elem.tag:
            continue
        if key is None or _key_of(candidate) == key:
            return candidate
    return None


def _merge(target_parent, source):
    for elem in source:
        operation = elem.attrib.get(_OPERATION, "merge")
        match = _find_match(target_parent, elem)
        if operation in ("delete", "remove"):
            if match is not None:
                target_parent.remove(match)
            elif operation == "delete":
                raise ValueError(f"data-missing: {elem.tag} {_key_of(elem)}")
            continue
        clean = copy.deepcopy(elem)
        clean.attrib.pop(_OPERATION, None)
        if match is None:
            target_parent.append(clean)
        elif len(elem) == 0:  # leaf: replace its value
            match.text = elem.text
        else:
            _merge(match, elem)


class MockSession:
    """Mimics the parts of an ncclient Manager the change workflow uses."""

    server_capabilities = ["urn:ietf:params:netconf:base:1.1"]

    def __init__(self, xml_text):
        ET.register_namespace("", NC_NS)
        self.root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
        self.saved = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def running_xml(self):
        return ET.tostring(self.root, encoding="unicode")

    def edit(self, payload):
        config = ET.fromstring(payload)
        _merge(self.root, config)

    def save(self):
        self.saved = True
