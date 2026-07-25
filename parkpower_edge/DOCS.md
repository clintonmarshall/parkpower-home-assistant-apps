# ParkPower Edge

ParkPower Edge securely binds one Home Assistant installation to one ParkPower
site. Generate a short-lived pairing code in **ParkPower → Edge connections**,
paste it into this App's configuration and start the App.

The App uses Home Assistant's Supervisor-provided API credential. You do not
need to create or paste a Home Assistant long-lived token. The pairing code is
single-use; ParkPower returns a site-scoped agent credential once and the App
stores it in its protected `/data` directory.

Version 0.2 adds outbound-only entity inventory sync and a disk-backed queue for
scheduled meter readings. ParkPower supplies only the paired site's outlet
mappings. If the portal is unavailable, up to 5,000 de-duplicated readings are
kept in `/data` and uploaded after connectivity returns.

The App polls for site-scoped commands. Its local allow-list accepts only
`button.press` for the exact `Reset Meter Reading` entity mapped to an outlet
returned by the paired-site configuration. It rejects other services, entities
or outlets, verifies the related energy register is near zero, and uploads an
immediate reading with an idempotent acknowledgement. It never accepts
arbitrary Home Assistant service-call payloads.

Do not expose port 8099 publicly. Home Assistant ingress provides the status
page through the authenticated Home Assistant interface.
