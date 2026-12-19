from abc import abstractmethod
from pathlib import Path

from app.core.services.mail import BaseTemplate


class AccountTemplate(BaseTemplate):
    def _get_dir(self) -> Path:
        return Path(__file__).resolve().parent / 'views'

    @abstractmethod
    def _get_name(self) -> str:
        raise NotImplementedError


class UserRegistration(AccountTemplate):
    def __init__(self, username: str, project_name: str, link: str):
        self.username = username
        self.project_name = project_name
        self.link = link

    def _get_name(self) -> str:
        return 'user_registration.html'


class EmailChange(AccountTemplate):
    def __init__(self, username: str, project_name: str, link: str):
        self.username = username
        self.project_name = project_name
        self.link = link

    def _get_name(self) -> str:
        return 'email_change.html'


class PasswordReset(AccountTemplate):
    def __init__(self, username: str, link: str, token: str, valid_minutes: int):
        self.username = username
        self.link = link
        self.token = token
        self.valid_minutes = valid_minutes

    def _get_name(self) -> str:
        return 'password_reset.html'
