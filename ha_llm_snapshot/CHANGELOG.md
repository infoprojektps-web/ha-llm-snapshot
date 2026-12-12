# 0.4.3

- Fix Home Assistant Supervisor schema: history timeout and priority patterns are valid option keys, not suffixed key names.
- Keep both settings in the default options and validate them with their proper types.
- Report the actual exporter version in snapshot metadata.

# 0.4.2

- Fix upgrade compatibility for installations whose saved options predate the new history timeout and priority settings.
- Preserve runtime defaults for missing optional settings; no existing user configuration is overwritten.

# 0.4.1

- Stable add-on stage; default retention one ZIP.
- 200 MiB default history budget, up to 500 MiB; configurable 20-minute collection budget.
- Independent resolution budgets, configurable entity priorities and recent windows first.
- Stream file hashing to reduce memory use for larger archives.

# 0.4.0

- Optional Recorder statistics and numeric history profiles.
- Persistent hourly PV forecast observations (opt-in).
- Coverage reports, request timeouts and bounded JSONL export.
- Compressed forecast archive and responsive asynchronous panel generation.
- English and Polish option descriptions and automated regression tests.

# Changelog

## 0.3.3

- Recursively discover every YAML/YML file in the Home Assistant configuration,
  including files placed in newly created user directories.
- Continue excluding secrets, hidden folders, databases, media, custom component
  source trees, and other technical directories.
- Add `config-export-report.json` with every discovered/exported file, excluded
  directory, and resolved `!include` target.
- Add package-file and configuration-directory counts to `snapshot-info.json`.

## 0.3.2

- Redact credentials embedded in URLs for every URI scheme, including camera
  streams such as `rtsp://user:password@host`, not only HTTP and HTTPS.

## 0.3.1

- Redact iCloud authentication-session fields such as `scnt`, `dsid`, and
  trusted-phone data found during validation against a real snapshot.
- Record expected non-JSON `.storage` files as skipped items instead of marking
  the complete JSON export as partial.
- Exclude registry history, saved traces, and HACS catalogue metadata from the
  dependency index to prevent false "missing entity" findings.

## 0.3.0

- Export every Lovelace dashboard through Home Assistant's read-only WebSocket
  API, including dashboards stored in UI/storage mode and Lovelace resources.
- Add an opt-in `.storage` export. Every source file must be valid JSON and is
  recursively filtered before it is written; raw `.storage` files are never copied.
- Preserve complete dashboard and storage lists without the diagnostic list limit.
- Include dashboard and filtered storage references in entity/service dependency
  analysis.

## 0.2.0

- Add `HEALTH_REPORT.md` and `health-report.json` with prioritized integration,
  device, entity, automation, repair, and update findings.
- Detect clusters of unavailable entities and identify automations that depend
  on them.
- Detect duplicate automation IDs and whole automations repeated with YAML
  anchors and aliases.
- Collect repairs on every diagnostic export and conditionally collect system
  logs plus targeted integration/device diagnostics when an issue is detected.
- Keep diagnostic collection best-effort: unavailable endpoints are recorded in
  the snapshot and never prevent the ZIP from being created.
- Bound noisy diagnostic collections and apply the mandatory credential filter.

## 0.1.1

- Preserve complete Home Assistant entity IDs, including long tracker IDs.
- Preserve technical identifiers such as local IP addresses, MAC addresses,
  VINs, serial numbers, device registry identifiers, and connections.
- Keep credential filtering mandatory for passwords, tokens, API keys,
  authorization data, cookies, webhooks, and private keys.
- Make location redaction optional and disabled by default for full technical
  analysis.
- Improve recognition of secret-bearing keys that contain spaces.

## 0.1.0

- Initial experimental release.
- Complete entity inventory from registry and runtime states.
- Device, area, floor, label, integration, and service exports.
- Sanitized YAML configuration export.
- Dependency index and basic diagnostics.
- Ingress panel for snapshot generation and ZIP download.
