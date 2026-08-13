# ParkPower Home Assistant Apps contributor guide

## Repository authority

- Forgejo is the source of truth and the canonical remote is `origin`.
- GitHub is a read-only compatibility mirror used by existing Home Assistant
  installations. Do not push branches, `main`, or tags directly to GitHub.
- Start changes from `origin/main`, use `codex/<component>-<outcome>` branches,
  and merge through a Forgejo pull request.

## Required verification

Before requesting review:

```bash
python3 -m pytest -q tests
python3 -m compileall -q parkpower_edge/app
git diff --check
```

Keep `parkpower_edge/config.yaml` and
`parkpower_edge/app/client.py::AGENT_VERSION` on the same version.

For a release candidate, also verify `README.md`, `parkpower_edge/DOCS.md` and
`RELEASING.md` describe that version and its compatibility boundary. A version
bump without matching user-facing release notes is incomplete.

## Releases

- Deploy the compatible ParkPower platform API before publishing an Edge app
  that consumes new additive API fields.
- Keep the GitHub repository URL in `repository.yaml` and app metadata so
  existing Home Assistant installations retain their app identity and `/data`.
- Forgejo's push mirror is the only writer to GitHub.
- Follow `RELEASING.md`: platform compatibility first, Forgejo validation on
  the exact commit, immutable protected tag, Runner publication, mirror
  verification, then one Home Assistant pilot update that preserves `/data`
  identity and confirms pairing, inventory, readings and command allow-lists.
- Publication, tag creation, mirror changes and the pilot App update each retain
  their normal confirmation gates. Never publish or install directly from a
  feature branch.

## BLE telemetry and control boundary

- ParkPower Edge reads the exact server-supplied `energy_entity_id`. For
  resilient outlets this should be the ParkPower BLE integration-owned unified
  `Meter Reading`; Edge must not guess or auto-remap entity IDs.
- Keep switch and reset entity IDs on the authenticated ESPHome device. BLE is
  read-only telemetry and must not authorize or carry a command.
- Home Assistant 2026.8 keeps the unified telemetry device separate from the
  ESPHome control device. Link them only when both advertise the same single,
  unambiguous stable six-hex ParkPower ID. Identity absence, disagreement or
  collision fails closed.
- Never add native and BLE cumulative values. They represent one retained
  meter register over two transports.
