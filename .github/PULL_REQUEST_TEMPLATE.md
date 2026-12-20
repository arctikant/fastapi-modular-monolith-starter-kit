## Summary

<!-- Briefly describe what this PR changes and why. -->

<!-- Related issue: Closes #123 -->

## Type of Change

- [ ] Bug fix
- [ ] Feature / enhancement
- [ ] Refactor / architecture
- [ ] Documentation / tooling / CI

## Verification

- [ ] `ruff check .` and `ruff format --check .` pass
- [ ] `ty check` passes
- [ ] `lint-imports` passes
- [ ] `pytest` passes (with new or updated tests covering the change)
- [ ] Alembic migrations reviewed and round-trip tested (`upgrade head` / `check` / `downgrade -1`) — *if models changed*
- [ ] Central wiring and docs updated (`app/bootstrap/`, `pyproject.toml`, `.sample.env`, `README.md`, `AGENTS.md`) — *if applicable*
