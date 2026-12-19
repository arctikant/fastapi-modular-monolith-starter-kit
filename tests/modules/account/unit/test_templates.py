from pathlib import Path

import pytest

from app.modules.account.emails.templates import EmailChange, PasswordReset, UserRegistration


class TestAccountTemplates:
    def test_templates_render_independent_of_cwd(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)

        cases = [
            (
                UserRegistration(
                    username='alice',
                    project_name='StarterKit',
                    link='https://example.com/verify-email?token=abc',
                ),
                ['alice', 'StarterKit', 'https://example.com/verify-email?token=abc'],
            ),
            (
                EmailChange(
                    username='bob',
                    project_name='StarterKit',
                    link='https://example.com/verify-email?token=def',
                ),
                ['bob', 'StarterKit', 'https://example.com/verify-email?token=def'],
            ),
            (
                PasswordReset(
                    username='carol',
                    link='https://example.com/reset-password?token=xyz',
                    token='xyz',
                    valid_minutes=30,
                ),
                ['carol', 'https://example.com/reset-password?token=xyz', 'xyz', '30'],
            ),
        ]

        for template, expected_values in cases:
            template.__class__._env = None
            rendered = template.render()
            assert rendered.strip()
            for expected in expected_values:
                assert expected in rendered
