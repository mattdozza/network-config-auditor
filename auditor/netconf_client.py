"""NETCONF retrieval of the running configuration (RFC 6241) using ncclient.

ncclient is imported inside fetch_running_config() rather than at the top, so the
offline --mock mode and the unit tests still work on machines where ncclient or its
lxml dependency can't load (for example, when Windows Smart App Control blocks lxml).
"""

# Subtree filter: only the two YANG models the baseline is written against.
RUNNING_CONFIG_FILTER = """
<filter xmlns="urn:ietf:params:xml:ns:netconf:base:1.0" type="subtree">
  <native xmlns="http://cisco.com/ns/yang/Cisco-IOS-XE-native"/>
  <interfaces xmlns="urn:ietf:params:xml:ns:yang:ietf-interfaces"/>
</filter>
"""


class NetconfError(Exception):
    """Raised when the device cannot be reached or returns an rpc-error."""


def fetch_running_config(host, port, username, password, timeout=30):
    """Open a NETCONF-over-SSH session and return the <data> XML as a string."""
    try:
        from ncclient import manager

        with manager.connect(
            host=host,
            port=port,
            username=username,
            password=password,
            hostkey_verify=False,  # lab/sandbox only; see Limitations
            device_params={"name": "iosxe"},
            allow_agent=False,
            look_for_keys=False,
            timeout=timeout,
        ) as session:
            reply = session.get_config(source="running", filter=RUNNING_CONFIG_FILTER)
            return reply.data_xml
    except Exception as exc:  # ncclient raises many transport/rpc types
        raise NetconfError(f"NETCONF get-config failed on {host}:{port}: {exc}") from exc


SAVE_CONFIG_RPC = '<save-config xmlns="http://cisco.com/yang/cisco-ia"/>'


def open_session(host, port, username, password, timeout=30):
    """Open a NETCONF-over-SSH session for several RPCs (used by the change workflow).

    Use it as a context manager: `with open_session(...) as session:`.
    """
    try:
        from ncclient import manager

        return manager.connect(
            host=host,
            port=port,
            username=username,
            password=password,
            hostkey_verify=False,  # lab/sandbox only; see Limitations
            device_params={"name": "iosxe"},
            allow_agent=False,
            look_for_keys=False,
            timeout=timeout,
        )
    except Exception as exc:
        raise NetconfError(f"NETCONF connection to {host}:{port} failed: {exc}") from exc


def get_running(session):
    """<get-config> on the running datastore with the same YANG subtree filter."""
    try:
        return session.get_config(source="running", filter=RUNNING_CONFIG_FILTER).data_xml
    except Exception as exc:
        raise NetconfError(f"NETCONF get-config failed: {exc}") from exc


def edit_running(session, payload):
    """Apply one <edit-config> payload (default operation: merge).

    IOS XE exposes a writable running datastore by default. If the device advertises
    :candidate instead, the change goes to the candidate and is committed.
    """
    try:
        if any(":candidate" in cap for cap in session.server_capabilities):
            session.edit_config(target="candidate", config=payload)
            session.commit()
        else:
            session.edit_config(target="running", config=payload)
    except Exception as exc:
        raise NetconfError(f"NETCONF edit-config failed: {exc}") from exc


def save_config(session):
    """Copy running-config to startup-config (cisco-ia:save-config RPC)."""
    try:
        from ncclient.xml_ import to_ele

        session.dispatch(to_ele(SAVE_CONFIG_RPC))
    except Exception as exc:
        raise NetconfError(f"NETCONF save-config failed: {exc}") from exc
