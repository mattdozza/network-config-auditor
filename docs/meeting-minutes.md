# Meeting Minutes

Automated Network Configuration Auditor · IT26210 – System Integration and Architecture (DEVASC)

Recorder: Matthew Mendoza · Scrum Leader: Crizza Malang

<!-- Fill in the meeting dates. Adjust any line that does not match what was said. -->

## Sprint 1 – Connect and retrieve

| | |
| --- | --- |
| **Date** | [YYYY-MM-DD] |
| **Attendees** | Crizza Malang, Matthew Mendoza |
| **Absent** | none |

**Sprint goal:** reach the router over NETCONF and read its running-config.

**Done**

- Created the GitHub repository with `main`, `develop` and feature branches, and the Kanban board.
- Got access to the DevNet IOS XE sandbox and confirmed NETCONF on port 830.
- Matthew: `netconf_client.py` runs `get-config` on the running datastore with a subtree filter for `Cisco-IOS-XE-native` and `ietf-interfaces`.
- Matthew: `parser.py` converts the XML reply into a Python dictionary and resolves YANG paths.

**Next**

- Matthew — write the golden configuration (YAML) and the comparison engine.
- Crizza — build the Webex alert module and the terminal compliance report.

**Blockers**

- Some IOS XE leaves (NTP servers, loopback IP) come back in other namespaces, so plain tag lookups missed them. Matthew to strip namespaces in the parser.

## Sprint 2 – Compare and alert

| | |
| --- | --- |
| **Date** | [YYYY-MM-DD] |
| **Attendees** | Crizza Malang, Matthew Mendoza |
| **Absent** | none |

**Sprint goal:** compare the running-config with the golden configuration and alert Level 1 Support.

**Done**

- Matthew: golden configuration with 8 rules (hostname, banner, NTP, DNS, interface descriptions, GigabitEthernet1 status, Loopback0 and its IPv4 address).
- Matthew: `comparator.py` checks each rule and builds the Expected vs. Actual table.
- Crizza: `webex_notifier.py` posts a markdown alert to the Webex space with the bot token.
- Crizza: `report.py` prints the compliance table and saves the JSON report and XML snapshot.

**Next**

- Crizza — unit tests for the report module; audit time and PASS/FAIL summary in the Webex alert; Webex setup guide in the README.
- Matthew — Jenkinsfile and GitHub webhook.

**Blockers**

- The shared sandbox is sometimes busy or changed by other users. Agreed to add a `--mock` mode and saved sample configs so testing does not depend on it.

## Sprint 3 – Test and automate

| | |
| --- | --- |
| **Date** | [YYYY-MM-DD] |
| **Attendees** | Crizza Malang, Matthew Mendoza |
| **Absent** | none |

**Sprint goal:** make the tool dependable with tests and CI/CD, and prepare the deliverables.

**Done**

- Crizza: `tests/test_report.py` (7 tests); audit time and PASS/FAIL line in the alert (4 tests); Webex setup section in the README.
- Matthew: Jenkins pipeline (lint, unit tests, smoke audit, live audit on `main`).
- Reviewed and merged pull requests #2, #3 and #4 into `develop`. 47 unit tests pass.

**Next**

- Both — live demo on the sandbox, record the video pitch, export the documentation to PDF.

**Blockers**

- none
