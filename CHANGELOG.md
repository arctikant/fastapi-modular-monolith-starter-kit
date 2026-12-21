# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-20

### Added

- **Architecture & Boundaries:** Layered Modular Monolith (`routes | listeners -> tasks -> services -> repositories -> models`), composition root (`app/bootstrap/`), typed cross-module `Gateway`s and `BaseEvent`/`@listener` bus, and `import-linter` wildcard + `protected` facade contracts.
- **Core Infrastructure:** Async SQLAlchemy 2.0 + `psycopg3` + Alembic (`BaseModel`, `SoftDeleteMixin`, `BaseRepository`, `paginate`), RFC 9457 Problem Details (`application/problem+json`) with OpenAPI integration, `ListQuery`, Redis caching (`RedisCacheService`), Redis rate limiting (`ConfigurableRateLimiter` with presets), Taskiq + Redis Streams queue and scheduler, `aiosmtplib` + Jinja2 async mail, `structlog` structured logging with `LoggingMiddleware` (`X-Request-ID`), `aioboto3` S3 storage (`S3StorageService`), and `/health` + `/ready` probes.
- **Built-in Modules:**
  - `account` — OAuth2-compatible JWT auth, unified DB-backed HMAC-SHA256 refresh/verification/reset tokens, registration, email verification, password reset, profile management, public users API, `AccountGateway`, and `UserCreated`/`UserDeleted` events.
  - `files` — Direct-to-S3 presigned upload/download flow, `UploadPolicy` registry, and scheduled expired-file cleanup.
  - `jobs` — Persistent background job tracking and status polling API.
- **Tooling, Testing & Deployment:** `uv` dependency management, `Ruff`, `ty`, `import-linter`, async `pytest` + `Factory Boy` + `HTTPX` + `Coverage.py`, multi-stage `Dockerfile` (`dev` and non-root `prod` stages), local Docker Compose stack (PostgreSQL 18, Redis 8, Mailpit, RustFS), GitHub Actions CI, and Dependabot.
- **Documentation & Community Standards:** `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, GitHub issue/PR templates, `.github/release.yml`, and progressive-disclosure AI-agent docs (`AGENTS.md` + `docs/agents/`).

[Unreleased]: https://github.com/arctikant/fastapi-modular-monolith-starter-kit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/arctikant/fastapi-modular-monolith-starter-kit/releases/tag/v0.1.0
