# Security Policy

## Reporting a vulnerability

Do not publish exploitable details, credentials, private configuration, or unredacted diagnostic bundles in a public issue.

Use GitHub's private vulnerability reporting / Security Advisories for this repository when available. Otherwise, contact the repository maintainer privately through the GitHub profile for `48ytw4q7zg-sudo`. Include the affected commit or release, a minimal reproduction, expected and observed behavior, and sanitized logs.

Reports are reviewed on a best-effort basis. No fixed response or remediation SLA is promised.

## Scope

This policy covers the Q-PET desktop application, local runtime orchestration, authentication and credential handling, component installation and updates, bundled third-party components, and release artifacts.

## Safe reporting

- Redact API keys, OAuth tokens, QQ identifiers, account data, local usernames, and private filesystem paths.
- Do not attach live credentials, private user conversations, or proprietary data.
- Do not test against systems or accounts you do not own or have permission to test.
- Preserve the affected version and relevant hashes where possible.

Q-PET integrates third-party components. A report about an upstream dependency may need coordinated disclosure with that project's maintainers as well.
