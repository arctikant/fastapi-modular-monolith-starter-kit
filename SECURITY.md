# Security Policy

## Supported Versions

Because this project is a starter kit meant to be forked or cloned as an application foundation, security fixes are applied to the latest `main` branch (and the latest tagged release, when published).

| Version / Branch | Supported |
| --- | --- |
| `main` (latest) | Yes |
| Older commits / tags | No |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, discussions, or pull requests.**

Report vulnerabilities privately using [GitHub Private Vulnerability Reporting](https://github.com/arctikant/fastapi-modular-monolith-starter-kit/security/advisories/new) (also available under the repository's **Security → Advisories** tab).

To help triage the issue quickly, please include:

- The affected module or component (for example: `app/modules/account` auth/JWT/tokens, `app/modules/files` presigned uploads, rate limiting, CORS/proxy headers, or configuration defaults).
- Minimal steps to reproduce or a proof of concept.
- The expected impact and any suggested mitigation, if you have one.

### Response Expectations

This repository is maintained on a best-effort basis by a solo maintainer. You can generally expect:

- **Acknowledgement:** within 3–5 business days.
- **Status update / fix timeline:** depending on severity and complexity.
- **Coordinated disclosure:** once a fix is merged and available, an advisory can be published crediting you (if desired).

## Deployment Security Reminders for Adopters

When building an application from this starter kit, keep these defaults in mind before deploying to production:

- `docker-compose.yaml` targets the `dev` stage of `Dockerfile` for local development only; for production deployments, build the default non-root `prod` target and run `./prestart.sh` as a dedicated migration step rather than inside every API replica.
- Replace all `changethis` placeholders and local development defaults in `.env` with production values — including a cryptographically strong `JWT_SECRET_KEY`, `POSTGRES_PASSWORD`, `S3_ACCESS_KEY`/`S3_SECRET_KEY`, `SMTP_TLS`, `BACKEND_CORS_ORIGINS`, `ENVIRONMENT`, and `USER_REGISTRATION_ALLOWED`.
- Keep `FORWARDED_ALLOW_IPS` restricted to trusted reverse-proxy IPs/CIDRs; never set it to `*` unless the app is strictly unreachable except through your trusted proxy.
- Restrict `/ready` (and optionally `/health`) to internal or cluster networks at your reverse proxy or ingress layer.
