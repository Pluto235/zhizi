from __future__ import annotations

import pwd
from dataclasses import dataclass

import pam


@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    full_name: str


class PamAuthenticator:
    def __init__(self, service: str = "login") -> None:
        self._service = service
        self._pam = pam.pam()

    def authenticate(self, username: str, password: str) -> AuthenticatedUser | None:
        if not username or not password:
            return None
        ok = self._pam.authenticate(username, password, service=self._service)
        if not ok:
            return None
        try:
            gecos = pwd.getpwnam(username).pw_gecos.split(",", 1)[0].strip()
        except KeyError:
            gecos = ""
        return AuthenticatedUser(username=username, full_name=gecos or username)
