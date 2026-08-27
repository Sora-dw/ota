# Security Policy

## Supported scope

The current release is an interview/demo platform for Mock Lab execution. It is not approved for production radio equipment.

## Safe defaults

- SSH/VISA device creation and execution are unavailable in v1.
- Runtime command import is unavailable in v1.
- Agent plans cannot contain raw command text.
- API device responses redact passwords.
- Missing SSH support fails closed; it never reports a simulated success.
- CORS is restricted to configured console origins.
- Every Agent execution requires approval for the exact current plan digest.

## Known limitations

- The demo API does not yet implement user authentication or RBAC.
- Device credentials are not backed by a production secret manager.
- SQLite is intended for a single-process demo deployment.
- Real SSH requires host-key policy, credential isolation, rate limits and a command sandbox before production use.

## Reporting a vulnerability

Do not publish credentials or device details in an issue. Contact the repository owner privately with reproduction steps, affected version and impact.
