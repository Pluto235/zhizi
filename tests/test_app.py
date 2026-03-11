from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.app import ProtonConfig, create_app


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            ProtonConfig(
                secret_key="test-secret",
                refresh_seconds=3,
                snapshot_cache_seconds=2,
            )
        )
        self.client = self.app.test_client()

    def _csrf_token(self) -> str:
        self.client.get("/login")
        with self.client.session_transaction() as session:
            return session["_csrf_token"]

    def test_login_page_is_accessible(self) -> None:
        response = self.client.get("/login")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Sophon Monitor", body)
        self.assertIn("Sophon Proton", body)
        self.assertNotIn("tagline", body)

    def test_dashboard_requires_authentication(self) -> None:
        response = self.client.get("/", follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_healthz_is_accessible_without_authentication(self) -> None:
        response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], "sophon-proton")
        self.assertEqual(payload["cache_available"], False)

    def test_login_rejects_missing_csrf(self) -> None:
        response = self.client.post(
            "/login",
            data={"username": "alice", "password": "secret"},
            follow_redirects=False,
        )

        self.assertEqual(response.status_code, 400)

    def test_login_rate_limit_blocks_repeated_failures(self) -> None:
        app = create_app(
            ProtonConfig(
                secret_key="test-secret",
                refresh_seconds=3,
                snapshot_cache_seconds=2,
                login_rate_limit_attempts=1,
                login_rate_limit_window_seconds=60,
            )
        )
        client = app.test_client()

        client.get("/login")
        with client.session_transaction() as session:
            csrf_token = session["_csrf_token"]

        with patch.object(app.extensions["proton_authenticator"], "authenticate", return_value=None):
            first = client.post("/login", data={"username": "alice", "password": "bad", "csrf_token": csrf_token})
            second = client.post("/login", data={"username": "alice", "password": "bad", "csrf_token": csrf_token})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)

    def test_dashboard_api_returns_snapshot_after_login(self) -> None:
        fake_snapshot = {
            "generated_at": "2026-03-10T12:00:00",
            "identity": {"hostname": "node01"},
            "overview": {
                "online_user_count": 0,
                "resource_user_count": 0,
                "gpu_used_count": 0,
                "gpu_total_count": 0,
                "memory_used_text": "0.0 B",
                "memory_total_text": "0.0 B",
                "load_average": {"one": 0.0, "five": 0.0, "fifteen": 0.0},
                "primary_disks": [],
            },
            "cpu": {
                "total_percent": 0.0,
                "per_core_percent": [],
                "logical_cores": 0,
                "physical_cores": 0,
                "load_average": {"one": 0.0, "five": 0.0, "fifteen": 0.0},
                "topology": {"socket_count": 0, "socket_groups": [], "topology_source": "unavailable"},
            },
            "memory": {
                "total_bytes": 0,
                "used_bytes": 0,
                "available_bytes": 0,
                "percent": 0.0,
                "swap_total_bytes": 0,
                "swap_used_bytes": 0,
            },
            "memory_by_user": [],
            "disks": [],
            "gpus": [],
            "gpu_error": None,
            "slurm_error": None,
            "online_users": [],
            "resource_users": [],
            "top_processes": [],
            "snapshot_status": {
                "source": "live",
                "is_stale": False,
                "age_seconds": 0.0,
                "cache_ttl_seconds": 2,
            },
            "recent_logins": [],
        }

        with patch.object(
            self.app.extensions["proton_authenticator"],
            "authenticate",
        ) as authenticate_mock, patch.object(
            self.app.extensions["proton_service"],
            "get_snapshot",
            return_value=fake_snapshot,
        ):
            authenticate_mock.return_value = type(
                "User",
                (),
                {"username": "alice", "full_name": "Alice"},
            )()
            csrf_token = self._csrf_token()
            login_response = self.client.post(
                "/login",
                data={"username": "alice", "password": "secret", "csrf_token": csrf_token},
                follow_redirects=False,
            )
            api_response = self.client.get("/api/dashboard")

        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(api_response.status_code, 200)
        self.assertEqual(api_response.get_json()["identity"]["hostname"], "node01")

    def test_logout_rejects_missing_csrf(self) -> None:
        with patch.object(self.app.extensions["proton_authenticator"], "authenticate") as authenticate_mock:
            authenticate_mock.return_value = type("User", (), {"username": "alice", "full_name": "Alice"})()
            csrf_token = self._csrf_token()
            self.client.post(
                "/login",
                data={"username": "alice", "password": "secret", "csrf_token": csrf_token},
                follow_redirects=False,
            )
            response = self.client.post("/logout", follow_redirects=False)

        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
