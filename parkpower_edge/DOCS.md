# ParkPower Edge

ParkPower Edge securely binds one Home Assistant installation to one ParkPower
site. Generate a short-lived pairing code in **ParkPower → Edge connections**,
paste it into this App's configuration and start the App.

The App uses Home Assistant's Supervisor-provided API credential. You do not
need to create or paste a Home Assistant long-lived token. The pairing code is
single-use; ParkPower returns a site-scoped agent credential once and the App
stores it in its protected `/data` directory.

After the App reports online and automatic recovery is enrolled, return to the
App configuration, clear the consumed pairing-code field and save. Restart the
App in an approved change window and confirm that the same agent identity comes
online without a new code. Do not clear `/data`: it contains the operating and
recovery identity that makes the pairing code unnecessary.

Version 0.5 stores a separate high-entropy recovery credential in `/data`.
ParkPower stores only its keyed digest. If the normal operating credential is
reset or rejected, Edge automatically exchanges the recovery credential for a
new operating credential. An administrator can test this from **ParkPower →
Edge connections → Reset credential** without changing Home Assistant
configuration.

Version 0.6 adds a read-only **Device reconciliation** view to the App's ingress
page. It compares Home Assistant's current device registry with every active
outlet at the paired ParkPower site and clearly separates:

- present in Home Assistant versus added on the ParkPower server;
- mapped to this Edge App versus mapped elsewhere or not mapped;
- Home Assistant availability versus ParkPower's last recorded outlet status;
- Home Assistant-reported software, model and hardware version; and
- the current billing tenant, assignment dates and assignment conflicts.

The view never changes a mapping or assignment. Resolve discrepancies in the
ParkPower admin screens, where those changes remain validated and audited.
The **Open ParkPower Admin** shortcut opens the admin dashboard on the
configured ParkPower server in a new browser tab.
Per-device and tenant details are rendered only inside authenticated Home
Assistant ingress; they are excluded from the App's `/health` response and
ParkPower fleet diagnostic uploads.

Version 0.7 recognises the stable six-character ParkPower ID reported by both
the ESPHome firmware and the ParkPower BLE fleet integration. This lets the
ParkPower server map the integration's unified cumulative energy sensor while
keeping relay switching and `Reset Meter Reading` on the authenticated native
ESPHome device. A cross-device mapping is accepted only when both devices have
the same unambiguous ParkPower ID; mismatched or conflicting identities are
rejected.

Changing the ParkPower domain does not require re-pairing. Update only
`parkpower_url`, save and restart the App. A Home Assistant backup restore keeps
the Edge identity and recovery credential. For a completely fresh installation
where `/data` is unavailable, choose **Replace installation** in ParkPower; its
single-use code moves the existing agent record and history to the new
installation instead of creating a duplicate.

ParkPower Edge includes outbound-only entity inventory sync and a disk-backed
queue for scheduled meter readings. ParkPower supplies the exact paired-agent
outlet allow-list for readings and commands, plus a read-only site inventory for
the reconciliation page. The broader inventory never expands the local command
allow-list. If the portal is unavailable, up to 5,000 de-duplicated readings are
kept in `/data` and uploaded after connectivity returns.

The App polls for site-scoped commands. Its local allow-list accepts only
`button.press` for the exact `Reset Meter Reading` entity mapped to an outlet
returned by the paired-site configuration. It rejects other services, entities
or outlets, verifies the related energy register is near zero, and uploads an
immediate reading with an idempotent acknowledgement. It never accepts
arbitrary Home Assistant service-call payloads.

Version 0.4 adds fleet diagnostics and explicitly requested off-device
backups. Diagnostics contain only operational measurements such as queue depth,
disk capacity, uptime and connection latency; they exclude credentials,
configuration, entity states and logs. A backup request uses Home Assistant's
dedicated Supervisor `backup` role, streams the Home Assistant archive to
ParkPower and verifies its SHA-256 digest.

Enable backup encryption in Home Assistant and keep its emergency kit somewhere
separate. ParkPower does not receive or store the backup encryption key, so an
encrypted archive cannot be restored without the kit.

Do not expose port 8099 publicly. Home Assistant ingress provides the status
page through the authenticated Home Assistant interface.
