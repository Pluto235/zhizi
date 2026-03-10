from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.services.dashboard import DashboardService


class DashboardServiceTests(unittest.TestCase):
    def test_snapshot_contains_expected_sections(self) -> None:
        service = DashboardService(cache_ttl_seconds=2)

        with patch("backend.services.dashboard.collect_identity", return_value={"hostname": "node01"}), patch(
            "backend.services.dashboard.collect_cpu",
            return_value={
                "total_percent": 12.5,
                "per_core_percent": [10.0, 15.0],
                "logical_cores": 2,
                "physical_cores": 1,
                "load_average": {"one": 0.1, "five": 0.2, "fifteen": 0.3},
                "topology": {"socket_count": 1, "socket_groups": [], "topology_source": "unavailable"},
            },
        ), patch(
            "backend.services.dashboard.collect_memory",
            return_value={
                "total_bytes": 1000,
                "used_bytes": 400,
                "available_bytes": 600,
                "percent": 40.0,
                "swap_total_bytes": 0,
                "swap_used_bytes": 0,
            },
        ), patch(
            "backend.services.dashboard.collect_disks",
            return_value=[
                {
                    "mountpoint": "/",
                    "used_bytes": 100,
                    "total_bytes": 1000,
                    "percent": 10.0,
                    "kind": "ssd",
                }
            ],
        ), patch(
            "backend.services.dashboard.collect_online_users",
            return_value=[{"username": "alice", "login_time": "2026-03-10T12:00:00"}],
        ), patch(
            "backend.services.dashboard.collect_recent_logins",
            return_value=[{"username": "alice", "terminal": "pts/0", "host": "-", "login_time_text": "Mar 10"}],
        ), patch(
            "backend.services.dashboard.collect_processes",
            return_value=[
                {
                    "username": "alice",
                    "pid": 123,
                    "cpu_percent": 5.0,
                    "rss_bytes": 1024,
                    "tty": "pts/0",
                    "command": "python",
                    "args": "python notebook.py",
                }
            ],
        ), patch(
            "backend.services.dashboard.collect_slurm_jobs",
            return_value={
                "jobs": [{"job_id": "12345", "username": "alice", "state": "R", "runtime": "00:10", "reason": "gpu", "name": "train"}],
                "error": None,
            },
        ), patch(
            "backend.services.dashboard.collect_gpu",
            return_value={
                "gpus": [
                    {
                        "index": 0,
                        "uuid": "gpu-0",
                        "name": "Tesla V100",
                        "utilization_percent": 5.0,
                        "memory_used_mb": 12000.0,
                        "memory_total_mb": 16384.0,
                        "temperature_c": 55.0,
                        "power_draw_w": 80.0,
                        "power_limit_w": 250.0,
                        "users": [{"username": "alice", "memory_mb": 12000.0}],
                    }
                ],
                "user_memory": {"alice": 12000.0},
                "error": None,
            },
        ), patch("backend.services.dashboard.is_human_account", return_value=True), patch(
            "backend.collectors.system.is_human_account",
            return_value=True,
        ):
            snapshot = service.get_snapshot()

        self.assertEqual(snapshot["identity"]["hostname"], "node01")
        self.assertIn("overview", snapshot)
        self.assertEqual(snapshot["overview"]["online_user_count"], 1)
        self.assertEqual(len(snapshot["online_users"]), 1)
        self.assertEqual(snapshot["online_users"][0]["username"], "alice")
        self.assertEqual(len(snapshot["resource_users"]), 1)
        self.assertEqual(snapshot["recent_logins"][0]["online"], True)
        self.assertEqual(len(snapshot["top_processes"]), 1)
        self.assertEqual(snapshot["top_processes"][0]["pid"], 123)
        self.assertEqual(snapshot["top_processes"][0]["task_type"], "notebook")
        self.assertEqual(snapshot["snapshot_status"]["source"], "live")
        self.assertEqual(snapshot["snapshot_status"]["is_stale"], False)
        self.assertEqual(snapshot["gpus"][0]["status"]["state"], "memory-hold")
        self.assertEqual(snapshot["gpus"][0]["users"][0]["slurm_job_ids"], ["12345"])
        self.assertIn("slurm", snapshot["gpus"][0]["users"][0]["task_types"])

    def test_snapshot_uses_cache_within_ttl(self) -> None:
        service = DashboardService(cache_ttl_seconds=10)
        calls = {"identity": 0}

        def fake_identity() -> dict[str, str]:
            calls["identity"] += 1
            return {"hostname": f"node{calls['identity']}"}

        with patch("backend.services.dashboard.collect_identity", side_effect=fake_identity), patch(
            "backend.services.dashboard.collect_cpu",
            return_value={
                "total_percent": 0.0,
                "per_core_percent": [],
                "logical_cores": 0,
                "physical_cores": 0,
                "load_average": {"one": 0.0, "five": 0.0, "fifteen": 0.0},
                "topology": {"socket_count": 0, "socket_groups": [], "topology_source": "unavailable"},
            },
        ), patch(
            "backend.services.dashboard.collect_memory",
            return_value={
                "total_bytes": 0,
                "used_bytes": 0,
                "available_bytes": 0,
                "percent": 0.0,
                "swap_total_bytes": 0,
                "swap_used_bytes": 0,
            },
        ), patch("backend.services.dashboard.collect_disks", return_value=[]), patch(
            "backend.services.dashboard.collect_online_users",
            return_value=[],
        ), patch("backend.services.dashboard.collect_recent_logins", return_value=[]), patch(
            "backend.services.dashboard.collect_processes",
            return_value=[],
        ), patch(
            "backend.services.dashboard.collect_slurm_jobs",
            return_value={"jobs": [], "error": None},
        ), patch(
            "backend.services.dashboard.collect_gpu",
            return_value={"gpus": [], "user_memory": {}, "error": None},
        ):
            first = service.get_snapshot()
            second = service.get_snapshot()

        self.assertEqual(first["identity"]["hostname"], "node1")
        self.assertEqual(second["identity"]["hostname"], "node1")
        self.assertEqual(calls["identity"], 1)
        self.assertEqual(first["snapshot_status"]["source"], "live")
        self.assertEqual(second["snapshot_status"]["source"], "cache")

    def test_snapshot_falls_back_to_stale_cache_on_refresh_error(self) -> None:
        service = DashboardService(cache_ttl_seconds=1)
        cached_snapshot = {
            "generated_at": "2026-03-10T12:00:00",
            "identity": {"hostname": "cached-node"},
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
            "cpu": {},
            "memory": {},
            "memory_by_user": [],
            "disks": [],
            "gpus": [],
            "gpu_error": None,
            "slurm_error": None,
            "online_users": [],
            "resource_users": [],
            "top_processes": [],
            "recent_logins": [],
        }
        service._snapshot_cache = cached_snapshot
        service._snapshot_cache_at = 0.0

        with patch("backend.services.dashboard.monotonic", side_effect=[2.0, 2.0, 2.0]), patch.object(
            service,
            "_collect_snapshot",
            side_effect=RuntimeError("boom"),
        ):
            snapshot = service.get_snapshot()

        self.assertEqual(snapshot["identity"]["hostname"], "cached-node")
        self.assertEqual(snapshot["snapshot_status"]["source"], "stale_cache")
        self.assertEqual(snapshot["snapshot_status"]["is_stale"], True)


if __name__ == "__main__":
    unittest.main()
