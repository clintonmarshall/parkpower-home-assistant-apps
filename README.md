# ParkPower Home Assistant Apps

Official Home Assistant App repository for ParkPower Platform.

Forgejo is the source of truth for branches, pull requests, CI and releases.
GitHub is the public compatibility mirror used by existing Home Assistant
installations.

## Install

1. In Home Assistant, open **Settings → Apps → App Store**.
2. Open the menu in the top-right corner and choose **Repositories**.
3. Add:

   `https://github.com/clintonmarshall/parkpower-home-assistant-apps`

4. Refresh the App Store and install **ParkPower Edge**.
5. In ParkPower, open **Admin → ParkPower Edge**, choose the organisation and
   site, and generate a one-time pairing code.
6. Configure the App with the ParkPower URL and pairing code, then start it.
7. When Edge is online and its recovery credential is enrolled, edit the App
   configuration, clear the consumed pairing-code field and save. During an
   approved change window, restart the App and confirm the same Edge agent
   returns online without a new code.

ParkPower Edge makes outbound HTTPS connections to ParkPower. Home Assistant
OS/Supervised provides its Home Assistant API credential automatically; no
long-lived Home Assistant token is entered into the App.

## Current capability

Version `0.7.0` recognises the stable six-character ParkPower ID on the native
ESPHome control device and the ParkPower BLE fleet integration's separate
unified telemetry device. This lets the platform map billing to one cumulative
`Meter Reading` that prefers native Wi-Fi/API data and falls back to passive
BLE, while switching and `Reset Meter Reading` remain on authenticated ESPHome.
Cross-device mapping fails closed unless both devices report the same
unambiguous ParkPower ID.

The App also provides a read-only device reconciliation view that compares
ParkPower server outlets with Home Assistant devices, mapping state, separate
server and local availability, HA-reported software, bay details and the
current billing tenant. It also provides outbound-only entity inventory,
scheduled meter delivery with a disk-backed offline queue, scoped meter-reset
and outlet-switch commands, privacy-bounded fleet diagnostics, and explicitly
requested off-device Home Assistant backup transport. Backup archives are
streamed to ParkPower and verified with SHA-256; enable Home Assistant backup
encryption and keep its emergency kit separately.

Edge now enrols a separate recovery credential in its protected `/data`
directory. If an administrator resets the normal operating credential, Edge
recovers automatically without a new pairing code. Changing a ParkPower domain
requires only a URL update. A Home Assistant backup restore preserves the Edge
identity; a completely fresh install can use a one-time **Replace
installation** code while retaining the existing ParkPower agent history.
Once initial pairing and recovery enrolment have succeeded, the single-use
pairing code is no longer required and should not remain saved in App options.

The App uses Home Assistant's dedicated Supervisor `backup` role. It does not
request the broader manager or administrator roles and cannot execute arbitrary
Home Assistant services.

This repository contains no customer credentials, ParkPower environment files,
Home Assistant tokens or NetBird setup keys.

Release and compatibility checks are defined in [RELEASING.md](RELEASING.md).
