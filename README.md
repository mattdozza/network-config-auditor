# Automated Network Configuration Auditor

A Python tool that pulls the **running-config** of a Cisco IOS XE device over **NETCONF**, checks it against a standardized baseline written as **YANG data-model paths**, and alerts **Level 1 Support Engineers** in a **Webex Teams** space when it finds discrepancies.

IT26210 – System Integration and Architecture (DEVASC) · Final Project

## How it works

```mermaid
flowchart LR
    Dev[Developer] -- git push --> GH[GitHub repo]
    GH -- webhook --> J[Jenkins pipeline]
    J -- lint + unit tests --> J
    J -- python -m auditor --> A[Auditor]
    A -- "NETCONF get-config (SSH :830)" --> R[Catalyst 9300 switch]
    R -- YANG XML --> A
    B[(baselines/*.yaml<br/>YANG paths)] --> A
    A -- "HTTPS POST /v1/messages" --> W[Webex Teams space<br/>Level 1 Support]
    A --> O[(output/ JSON report<br/>+ XML snapshot)]
```

1. `netconf_client.py` opens a NETCONF session with `ncclient` and runs `<get-config>` on the `running` datastore, filtered to the `Cisco-IOS-XE-native` and `ietf-interfaces` YANG models.
2. `parser.py` turns the XML reply into Python dicts and resolves YANG-style paths such as `interfaces/interface[name=GigabitEthernet0/0]/enabled`.
3. `comparator.py` compares each parameter with the golden configuration in `baselines/iosxe_baseline.yaml` and builds an Expected vs. Actual compliance table.
4. `webex_notifier.py` formats them as markdown and posts them to the support space through the Webex REST API.
5. `report.py` prints the running-config and the compliance table, and saves a JSON report plus the raw XML snapshot to `output/`.

## Quick start

```bash
git clone https://github.com/mattdozza/network-config-auditor.git
cd network-config-auditor
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env    # then fill in device and Webex values
```

Run against the device:

```bash
python -m auditor
```

Run offline against a saved config (no device or Webex needed):

```bash
python -m auditor --mock samples/running_config_drifted.xml --no-alert
```

| Option | Purpose |
| --- | --- |
| `--baseline FILE` | Baseline to audit against (default `baselines/iosxe_baseline.yaml`) |
| `--mock FILE` | Read the running-config from an XML file instead of the device |
| `--no-alert` | Do not post to Webex Teams |
| `--output DIR` | Where reports and snapshots are written (default `output/`) |
| `--quiet` | Skip printing the running-config |

Exit codes: `0` compliant · `1` discrepancies found · `2` error (device unreachable, bad baseline).

## The golden configuration

The YANG models define the structure of the configuration; the baseline defines the values the organization expects. It audits 8 parameters:

| Rule | Parameter | YANG path |
| --- | --- | --- |
| SYS-001 | Hostname | `native/hostname` |
| SYS-002 | Login banner | `native/banner/motd/banner` |
| SYS-003 | NTP servers | `native/ntp/server/server-list` |
| SYS-004 | DNS servers | `native/ip/name-server/no-vrf-ordered` |
| INT-001 | GigabitEthernet0/0 admin status | `interfaces/interface[name=GigabitEthernet0/0]/enabled` |
| INT-002 | Interface descriptions | `interfaces/interface/description` |
| INT-003 | Loopback0 exists | `interfaces/interface[name=Loopback0]` |
| INT-004 | Loopback0 IPv4 address | `interfaces/interface[name=Loopback0]/ipv4/address/ip` |

Each rule names a YANG node path, a check and a severity:

```yaml
- id: SYS-003
  description: Approved NTP servers are configured
  path: native/ntp/server/server-list     # Cisco-IOS-XE-native
  check: list_contains
  field: ip-address
  expected: [10.10.20.1, 10.10.20.2]
  severity: high
```

Checks: `equals`, `not_equals`, `contains`, `matches` (regex), `present`, `absent`, `list_contains`, `each_has`.

## Webex setup

The auditor posts alerts as a **Webex bot**, so it needs a bot token and the ID of the space to post in.

1. **Create the bot.** Sign in at [developer.webex.com](https://developer.webex.com), open *My Webex Apps → Create a New App → Create a Bot*, and give it a name, a username and an icon. Copy the **Bot access token** shown after you create it. Webex shows it only once (you can regenerate it later).
2. **Create the space.** In the Webex app, create a space called **Level 1 Support** and add the support engineers.
3. **Add the bot to the space.** In the space, choose *Add people* and enter the bot's username (`<name>@webex.bot`). A bot can post only in spaces it belongs to.
4. **Get the room ID.** List the bot's spaces with its token:

   ```bash
   curl -H "Authorization: Bearer $WEBEX_BOT_TOKEN" https://webexapis.com/v1/rooms
   ```

   Copy the `id` of the item whose `title` is `Level 1 Support`. You can also use *Try it* on the [List Rooms](https://developer.webex.com/docs/api/v1/rooms/list-rooms) page.
5. **Configure the auditor.** Put both values in `.env` (never commit this file):

   ```
   WEBEX_BOT_TOKEN=<bot access token>
   WEBEX_ROOM_ID=<room id>
   ```

6. **Send a test alert.** Run the drifted sample with alerts on:

   ```bash
   python -m auditor --mock samples/running_config_drifted.xml
   ```

   The output ends with `[webex] Alert sent to Level 1 Support (message ...)` and the alert appears in the space. A `401` error means the token is wrong; a `404` usually means the bot isn't in the space or the room ID is wrong.

In Jenkins, the same values are stored as the credentials `webex-bot-token` and `webex-room-id`.

## Demo

The demo target is the DevNet **Catalyst 9300** on-demand sandbox (IOS XE 26.02), reached at `10.10.20.181` over the sandbox VPN.

1. Make the switch compliant (SSH to it, then `configure terminal`):

   ```
   hostname MNL-SW-01
   banner motd ^Authorized access only. Activity is monitored.^
   ntp server 10.10.20.1
   ntp server 10.10.20.2
   ip name-server 8.8.8.8 8.8.4.4
   interface Loopback0
    description Router ID
    ip address 10.255.255.1 255.255.255.255
   interface GigabitEthernet0/0
    description Management
   interface range TenGigabitEthernet1/0/1 - 24
    description Access port
   interface range TenGigabitEthernet1/1/1 - 8
    description Uplink
   interface range TwentyFiveGigE1/1/1 - 8
    description Uplink
   interface range HundredGigE1/1/1 - 2
    description Uplink
   interface Vlan1
    description Default VLAN
   end
   ```

   Run `python -m auditor`: every row passes.
2. Introduce drift by hand: `banner motd ^Welcome to the lab switch^` and `no ntp server 10.10.20.2`.
3. Run `python -m auditor` again: the table shows the failures and the alert appears in the Webex room.
4. Push a commit to GitHub and show Jenkins running the tests.

Do not change the sandbox's user accounts, reload the switch or change its software image.

## L1 change requests (Project Activity 5)

Level 1 Support Engineers have no management access to the network, so simple customer requests used to be escalated to L2. `python -m auditor.change` lets an L1 engineer apply a pre-approved change request, and it runs the whole process:

1. **Verify the current running-config.** NETCONF `<get-config>` on `running`, printed as a summary and saved as `*_before.xml`.
2. **Make the changes.** One NETCONF `<edit-config>` (merge) per change, built from YANG models.
3. **Verify the changes.** `<get-config>` again; each changed YANG leaf is checked (PASS/FAIL).
4. **Verify the new running-config.** Summary, a before/after diff, and the golden-configuration audit, saved as `*_after.xml` plus a `*_change.json` report.
5. **Notify Webex Teams.** A markdown message to the L1/L2 space (same bot and room as the audit alerts).

```mermaid
flowchart LR
    L1[L1 SE] -- change request YAML --> C[python -m auditor.change]
    C -- "1. get-config" --> R[Catalyst 9300]
    C -- "2. edit-config (YANG XML)" --> R
    C -- "3-4. get-config + verify + audit" --> R
    C -- "5. POST /v1/messages" --> W[Webex space: L1 + L2 SEs]
```

The three changes in `changes/l1_request.yaml`:

| # | Change | YANG model | Node |
| --- | --- | --- | --- |
| 1 | Description on `TenGigabitEthernet1/0/1` | `ietf-interfaces` (RFC 8343) | `interfaces/interface/description` |
| 2 | New `Loopback100` with `10.100.100.1/32` | `ietf-interfaces` + `ietf-ip` (RFC 8344) | `interface/ipv4/address` |
| 3 | MOTD banner with a maintenance notice | `Cisco-IOS-XE-native` | `native/banner/motd/banner` |

```bash
python -m auditor.change --dry-run                                  # show the NETCONF payloads only
python -m auditor.change                                            # apply to the switch, notify Webex
python -m auditor.change --request changes/l1_request_revert.yaml   # undo, back to the baseline
python -m auditor.change --mock samples/running_config_compliant.xml --no-alert   # offline
```

| Option | Purpose |
| --- | --- |
| `--request FILE` | Change request to apply (default `changes/l1_request.yaml`) |
| `--dry-run` | Print the `<edit-config>` payloads and stop |
| `--mock FILE` | Apply the changes to a saved running-config instead of the device |
| `--save` | Copy running-config to startup-config (`cisco-ia:save-config`) after every change verifies |
| `--no-alert` | Do not post to Webex Teams |
| `--baseline FILE`, `--output DIR` | As for the auditor |

Exit codes: `0` every change verified · `1` a change failed or did not verify · `2` error.

Guardrails: only the three change types above are accepted; `GigabitEthernet0/0` (management) and `Loopback0` (router ID) are protected; interface names, IPv4 addresses and text are validated before anything is sent; and if one `<edit-config>` fails, the remaining changes are skipped and the Webex message asks L2 to review.

## Tests and CI/CD

```bash
python -m pytest          # 68 unit tests, NETCONF and Webex are mocked
flake8 auditor tests
```

The `Jenkinsfile` runs on every push: install → lint → unit tests (JUnit report) → smoke audit of the sample config → mock run of the L1 change workflow → live NETCONF audit on `main`. A live audit that finds drift marks the build **UNSTABLE** and sends the Webex alert. Credentials (`iosxe-sandbox`, `webex-bot-token`, `webex-room-id`) are stored in Jenkins, never in the repo.

## Branching strategy

- `main` is always deployable and protected; changes arrive only by pull request.
- `develop` collects finished features for the sprint.
- Feature branches: `feature/<short-name>` (e.g. `feature/webex-alerts`), one per backlog item.
- Each pull request needs one reviewer's approval and a green Jenkins build before merge.

## Project structure

```
auditor/            Python package (cli, netconf_client, parser, comparator, webex_notifier, report,
                    change, changes, mock_device)
changes/            L1 change requests (YAML)
baselines/          YANG-path baseline rules (YAML)
samples/            Saved NETCONF replies for offline demos and tests
tests/              unittest test suite
Jenkinsfile         CI/CD pipeline
```

## Team

| Proponent | Role |
| --- | --- |
| Crizza Malang | Scrum Leader / API Integration & QA Engineer |
| Matthew Mendoza | Recorder / Network Automation Developer |

## Limitations

Built for lab use: the auditor reports drift but does not fix it, and the change tool accepts only three change types; IOS XE only; IPv4 only; routing protocols, ACLs and QoS are not audited; credentials live in environment variables, not a vault; one device per run.
