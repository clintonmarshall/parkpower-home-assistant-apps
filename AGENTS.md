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

## Releases

- Deploy the compatible ParkPower platform API before publishing an Edge app
  that consumes new additive API fields.
- Keep the GitHub repository URL in `repository.yaml` and app metadata so
  existing Home Assistant installations retain their app identity and `/data`.
- Forgejo's push mirror is the only writer to GitHub.
