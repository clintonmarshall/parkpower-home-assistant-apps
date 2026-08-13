# ParkPower Edge release procedure

Forgejo is authoritative. GitHub is the compatibility distribution mirror for
existing Home Assistant installations; it is never the place where a ParkPower
Edge release is authored or merged.

## Compatibility and version gates

1. If the Edge App consumes a new platform field or endpoint, deploy the
   backward-compatible platform API first and verify production health.
2. Keep `parkpower_edge/config.yaml` and
   `parkpower_edge/app/client.py::AGENT_VERSION` identical.
3. Update `README.md` and `parkpower_edge/DOCS.md` for the same version,
   including compatibility, migration and rollback notes.
4. Run the tests, compile check and `git diff --check` from `AGENTS.md`.
5. Require the authoritative Forgejo validation workflow to pass on the exact
   release commit.

## Publication

Publication requires fresh target-specific confirmation. Create a new immutable
protected version tag at the exact validated commit. Do not retag, publish from
a branch, bypass Forgejo checks or push directly to GitHub.

A trusted Forgejo Runner publishes the approved tag and lets Forgejo's push
mirror update GitHub. Verify that Forgejo and GitHub resolve the release tag and
`main` to the expected approved commits. Do not register both Forgejo and GitHub
repositories in one Home Assistant instance because they expose the same App
slug.

## Home Assistant pilot

After publication, update one explicitly approved pilot Home Assistant before
broader rollout:

1. Record the current App version and confirm a current Home Assistant backup.
2. Preserve the App's `/data` volume; it contains the stable installation
   identity and recovery credential.
3. Install the published version through the existing App repository and start
   it normally.
4. Confirm the App version, paired agent identity, heartbeat, inventory sync,
   meter upload and bounded command allow-list.
5. For a unified BLE outlet, confirm the same stable ParkPower ID links the
   integration-owned energy sensor to the native ESPHome switch/reset device.
6. Disable Wi-Fi on only an approved canary meter and confirm the unified energy
   value continues over BLE while native control entities become unavailable.
7. Restore Wi-Fi and confirm the value returns to native without rollback or
   double counting.

Do not use the BLE path for switching or reset tests. It is telemetry-only.

## Rollback

Keep the previous published App version available. A rollback is a separately
confirmed Home Assistant change: select the previous published version, retain
`/data`, restart the App, and repeat identity, heartbeat, inventory and reading
checks. If a release changed the platform contract, confirm the deployed
platform remains backward compatible before rolling Edge back.
