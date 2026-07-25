# ParkPower Edge

ParkPower Edge securely binds one Home Assistant installation to one ParkPower
site. Generate a short-lived pairing code in **ParkPower → Edge connections**,
paste it into this App's configuration and start the App.

The App uses Home Assistant's Supervisor-provided API credential. You do not
need to create or paste a Home Assistant long-lived token. The pairing code is
single-use; ParkPower returns a site-scoped agent credential once and the App
stores it in its protected `/data` directory.

This first release reports connection health and Home Assistant version only.
Meter inventory, buffered measurements, reviewed entity naming and managed
backup transfer will be added as separate capabilities.

Do not expose port 8099 publicly. Home Assistant ingress provides the status
page through the authenticated Home Assistant interface.
