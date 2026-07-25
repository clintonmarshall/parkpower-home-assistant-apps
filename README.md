# ParkPower Home Assistant Apps

Official Home Assistant App repository for ParkPower Platform.

## Install

1. In Home Assistant, open **Settings → Apps → App Store**.
2. Open the menu in the top-right corner and choose **Repositories**.
3. Add:

   `https://github.com/clintonmarshall/parkpower-home-assistant-apps`

4. Refresh the App Store and install **ParkPower Edge**.
5. In ParkPower, open **Admin → ParkPower Edge**, choose the organisation and
   site, and generate a one-time pairing code.
6. Configure the App with the ParkPower URL and pairing code, then start it.

ParkPower Edge makes outbound HTTPS connections to ParkPower. Home Assistant
OS/Supervised provides its Home Assistant API credential automatically; no
long-lived Home Assistant token is entered into the App.

## Current capability

Version `0.2.1` adds outbound-only entity inventory, scheduled meter delivery
with a disk-backed offline queue, and tightly scoped meter-reset commands.
Reset commands can only press the exact `Reset Meter Reading` button mapped to
an outlet, must verify the persistent energy register is near zero, and upload
an immediate reading and idempotent acknowledgement.

This repository contains no customer credentials, ParkPower environment files,
Home Assistant tokens or NetBird setup keys.
