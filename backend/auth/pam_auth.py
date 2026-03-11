from __future__ import annotations

from pathlib import Path
import pwd
from dataclasses import dataclass

import pam

NON_LOGIN_SHELLS = {"nologin", "false", "sync"}


@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    full_name: str


class PamAuthenticator:
    def __init__(self, service: str = "sshd") -> None:
        self._service = service

    def _is_allowed_user(self, username: str) -> bool:
        if username == "root":
            return False
        try:
            account = pwd.getpwnam(username)
        except KeyError:
            return False
        shell_name = Path(account.pw_shell or "").name
        if shell_name in NON_LOGIN_SHELLS:
            return False
        if account.pw_uid < 1000:
            return False
        if not (account.pw_dir or "").startswith("/home/"):
            return False
        return True

    def authenticate(self, username: str, password: str) -> AuthenticatedUser | None:
        if not username or not password:
            return None
        if not self._is_allowed_user(username):
            return None
        pam_client = pam.pam()
        ok = pam_client.authenticate(username, password, service=self._service)
        if not ok:
            return None
        try:
            gecos = pwd.getpwnam(username).pw_gecos.split(",", 1)[0].strip()
        except KeyError:
            gecos = ""
        return AuthenticatedUser(username=username, full_name=gecos or username)
