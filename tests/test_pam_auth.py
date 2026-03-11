from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from backend.auth.pam_auth import AuthenticatedUser, PamAuthenticator


class PamAuthenticatorTests(unittest.TestCase):
    def test_authenticate_creates_fresh_pam_client_per_attempt(self) -> None:
        first_client = Mock()
        first_client.authenticate.return_value = False
        second_client = Mock()
        second_client.authenticate.return_value = True

        with patch("backend.auth.pam_auth.pam.pam", side_effect=[first_client, second_client]), patch(
            "backend.auth.pam_auth.pwd.getpwnam",
            return_value=type(
                "PwdEntry",
                (),
                {"pw_gecos": "Alice,,,", "pw_shell": "/bin/bash", "pw_uid": 1001, "pw_dir": "/home/alice"},
            )(),
        ):
            authenticator = PamAuthenticator()
            first = authenticator.authenticate("alice", "bad")
            second = authenticator.authenticate("alice", "good")

        self.assertIsNone(first)
        self.assertEqual(second, AuthenticatedUser(username="alice", full_name="Alice"))
        first_client.authenticate.assert_called_once_with("alice", "bad", service="sshd")
        second_client.authenticate.assert_called_once_with("alice", "good", service="sshd")

    def test_default_service_is_sshd(self) -> None:
        pam_client = Mock()
        pam_client.authenticate.return_value = True

        with patch("backend.auth.pam_auth.pam.pam", return_value=pam_client), patch(
            "backend.auth.pam_auth.pwd.getpwnam",
            return_value=type(
                "PwdEntry",
                (),
                {"pw_gecos": "Alice,,,", "pw_shell": "/bin/bash", "pw_uid": 1001, "pw_dir": "/home/alice"},
            )(),
        ):
            authenticator = PamAuthenticator()
            authenticator.authenticate("alice", "secret")

        pam_client.authenticate.assert_called_once_with("alice", "secret", service="sshd")

    def test_root_and_system_users_are_rejected_before_pam(self) -> None:
        with patch("backend.auth.pam_auth.pam.pam") as pam_factory, patch(
            "backend.auth.pam_auth.pwd.getpwnam",
            side_effect=[
                type("PwdEntry", (), {"pw_shell": "/bin/bash", "pw_uid": 65534, "pw_dir": "/nonexistent"})(),
            ],
        ):
            authenticator = PamAuthenticator()
            root_result = authenticator.authenticate("root", "secret")
            nobody_result = authenticator.authenticate("nobody", "secret")

        self.assertIsNone(root_result)
        self.assertIsNone(nobody_result)
        pam_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
