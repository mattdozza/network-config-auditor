"""Automated Network Configuration Auditor.

Pulls a device's running-config over NETCONF, checks it against a YANG-path
baseline, and alerts Level 1 Support Engineers in Webex Teams when it drifts.
"""

__version__ = "1.0.0"
