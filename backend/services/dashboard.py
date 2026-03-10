from __future__ import annotations

import logging
import secrets
from datetime import datetime
from threading import Lock
from time import monotonic
from typing import Any

from backend.collectors.system import (
    build_resource_owners,
    classify_gpu_counts,
    collect_cpu,
    collect_disks,
    collect_gpu,
    collect_identity,
    collect_memory,
    collect_online_users,
    collect_processes,
    collect_recent_logins,
    collect_slurm_jobs,
    is_human_account,
    summarize_users,
)


def format_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TiB"


def infer_task_type(process: dict[str, Any], slurm_job_usernames: set[str]) -> str:
    args = (process.get("args") or "").lower()
    if any(token in args for token in ("jupyter", "ipykernel", "tensorboard", "notebook")):
        return "notebook"
    if any(token in args for token in ("srun", "sbatch", "slurmstepd")) or process.get("username") in slurm_job_usernames:
        return "slurm"
    tty = process.get("tty") or ""
    if tty and tty != "?":
        return "interactive"
    return "batch"


def classify_gpu_status(utilization_percent: float | None, memory_used_mb: float | None, memory_total_mb: float | None) -> dict[str, Any]:
    utilization = utilization_percent or 0.0
    memory_used = memory_used_mb or 0.0
    memory_total = memory_total_mb or 0.0
    memory_percent = round((memory_used / memory_total * 100.0), 1) if memory_total > 0 else 0.0

    if memory_used <= 256 and utilization < 10:
        return {
            "state": "idle",
            "label": "Idle",
            "hint": "当前空闲，可直接使用。",
            "memory_percent": memory_percent,
        }
    if memory_percent >= 35 and utilization < 15:
        return {
            "state": "memory-hold",
            "label": "Memory Hold",
            "hint": "显存占用较高，但计算利用率偏低。",
            "memory_percent": memory_percent,
        }
    if utilization >= 60:
        return {
            "state": "compute",
            "label": "Compute",
            "hint": "高负载计算中。",
            "memory_percent": memory_percent,
        }
    return {
        "state": "active",
        "label": "Active",
        "hint": "当前有任务占用。",
        "memory_percent": memory_percent,
    }


class DashboardService:
    def __init__(self, cache_ttl_seconds: int = 2) -> None:
        self.secret_key = secrets.token_hex(24)
        self._logger = logging.getLogger("proton.dashboard")
        self._cache_ttl_seconds = max(1, cache_ttl_seconds)
        self._snapshot_cache: dict[str, Any] | None = None
        self._snapshot_cache_at = 0.0
        self._snapshot_lock = Lock()

    def get_snapshot(self) -> dict[str, Any]:
        cached = self._read_cached_snapshot()
        if cached is not None:
            return self._with_snapshot_status(cached, source="cache", age_seconds=monotonic() - self._snapshot_cache_at)

        with self._snapshot_lock:
            cached = self._read_cached_snapshot()
            if cached is not None:
                return self._with_snapshot_status(
                    cached,
                    source="cache",
                    age_seconds=monotonic() - self._snapshot_cache_at,
                )

            try:
                snapshot = self._collect_snapshot()
            except Exception:
                if self._snapshot_cache is not None:
                    self._logger.exception("Snapshot refresh failed; serving stale cache")
                    return self._with_snapshot_status(
                        self._snapshot_cache,
                        source="stale_cache",
                        age_seconds=monotonic() - self._snapshot_cache_at,
                    )
                raise

            self._snapshot_cache = snapshot
            self._snapshot_cache_at = monotonic()
            return self._with_snapshot_status(snapshot, source="live", age_seconds=0.0)

    def _read_cached_snapshot(self) -> dict[str, Any] | None:
        if self._snapshot_cache is None:
            return None
        if monotonic() - self._snapshot_cache_at >= self._cache_ttl_seconds:
            return None
        return self._snapshot_cache

    def _with_snapshot_status(self, snapshot: dict[str, Any], source: str, age_seconds: float) -> dict[str, Any]:
        decorated = dict(snapshot)
        decorated["snapshot_status"] = {
            "source": source,
            "is_stale": source == "stale_cache",
            "age_seconds": round(max(0.0, age_seconds), 2),
            "cache_ttl_seconds": self._cache_ttl_seconds,
        }
        return decorated

    def _collect_snapshot(self) -> dict[str, Any]:
        identity = collect_identity()
        cpu = collect_cpu()
        memory = collect_memory()
        disks = collect_disks()
        online_sessions = collect_online_users()
        recent_logins = collect_recent_logins(limit=20)
        processes = collect_processes()
        slurm = collect_slurm_jobs()
        gpu = collect_gpu(processes)
        slurm_job_usernames = {job["username"] for job in slurm["jobs"]}

        users = summarize_users(
            processes=processes,
            online_sessions=online_sessions,
            slurm_jobs=slurm["jobs"],
            gpu_user_memory=gpu["user_memory"],
        )
        classify_gpu_counts(users, gpu["gpus"])
        resource_owners = build_resource_owners(users)
        resource_by_username = {item["username"]: item for item in resource_owners}

        online_users: list[dict[str, Any]] = []
        by_username: dict[str, dict[str, Any]] = {}
        for usage in resource_owners:
            by_username[usage["username"]] = usage

        session_count_by_user: dict[str, int] = {}
        login_times_by_user: dict[str, list[str]] = {}
        for session in online_sessions:
            session_count_by_user[session["username"]] = session_count_by_user.get(session["username"], 0) + 1
            login_times_by_user.setdefault(session["username"], []).append(session["login_time"])

        for username, session_count in sorted(session_count_by_user.items()):
            usage = by_username.get(
                username,
                {
                    "cpu_percent": 0.0,
                    "memory_bytes": 0,
                    "gpu_count": 0,
                    "gpu_memory_mb": 0.0,
                    "task_types": [],
                },
            )
            online_users.append(
                {
                    "username": username,
                    "session_count": session_count,
                    "login_times": sorted(login_times_by_user.get(username, [])),
                    "resource_summary": {
                        "cpu_percent": round(usage["cpu_percent"], 1),
                        "memory_text": format_bytes(usage["memory_bytes"]),
                        "gpu_count": usage["gpu_count"],
                        "gpu_memory_mb": usage["gpu_memory_mb"],
                        "task_types": usage["task_types"],
                    },
                }
            )

        online_usernames = {item["username"] for item in online_users}
        for record in recent_logins:
            record["online"] = record["username"] in online_usernames

        used_gpu_count = sum(1 for gpu_item in gpu["gpus"] if (gpu_item.get("memory_used_mb") or 0) > 0)
        overview = {
            "online_user_count": len(online_users),
            "resource_user_count": len(resource_owners),
            "gpu_used_count": used_gpu_count,
            "gpu_total_count": len(gpu["gpus"]),
            "memory_used_text": format_bytes(memory["used_bytes"]),
            "memory_total_text": format_bytes(memory["total_bytes"]),
            "load_average": cpu["load_average"],
            "primary_disks": [
                {
                    "mountpoint": item["mountpoint"],
                    "used_text": format_bytes(item["used_bytes"]),
                    "total_text": format_bytes(item["total_bytes"]),
                    "percent": item["percent"],
                    "kind": item["kind"],
                }
                for item in disks[:3]
            ],
        }

        top_processes = []
        for process in sorted(processes, key=lambda item: (-item["cpu_percent"], -item["rss_bytes"], item["pid"]))[:15]:
            if not is_human_account(process["username"]):
                continue
            top_processes.append(
                {
                    "username": process["username"],
                    "pid": process["pid"],
                    "cpu_percent": round(process["cpu_percent"], 1),
                    "memory_bytes": process["rss_bytes"],
                    "memory_text": format_bytes(process["rss_bytes"]),
                    "tty": process["tty"],
                    "command": process["command"],
                    "args": process["args"],
                    "task_type": infer_task_type(process, slurm_job_usernames),
                }
            )

        gpu_cards = []
        for gpu_item in gpu["gpus"]:
            status = classify_gpu_status(
                gpu_item.get("utilization_percent"),
                gpu_item.get("memory_used_mb"),
                gpu_item.get("memory_total_mb"),
            )
            enriched_users = []
            for user in gpu_item.get("users", []):
                usage = resource_by_username.get(
                    user["username"],
                    {
                        "task_types": [],
                        "slurm_jobs": [],
                    },
                )
                enriched_users.append(
                    {
                        **user,
                        "task_types": usage.get("task_types", []),
                        "slurm_job_ids": [job["job_id"] for job in usage.get("slurm_jobs", [])[:3]],
                    }
                )
            power_limit = gpu_item.get("power_limit_w") or 0.0
            power_draw = gpu_item.get("power_draw_w") or 0.0
            gpu_cards.append(
                {
                    **gpu_item,
                    "memory_percent": status["memory_percent"],
                    "status": {
                        "state": status["state"],
                        "label": status["label"],
                        "hint": status["hint"],
                    },
                    "power_percent": round((power_draw / power_limit * 100.0), 1) if power_limit > 0 else None,
                    "users": enriched_users,
                }
            )

        return {
            "generated_at": datetime.now().isoformat(),
            "identity": identity,
            "overview": overview,
            "cpu": cpu,
            "memory": memory,
            "memory_by_user": [
                {"username": item["username"], "memory_bytes": item["memory_bytes"]}
                for item in sorted(resource_owners, key=lambda entry: (-entry["memory_bytes"], entry["username"]))
                if item["memory_bytes"] > 0
            ],
            "disks": disks,
            "gpus": gpu_cards,
            "gpu_error": gpu["error"],
            "slurm_error": slurm["error"],
            "online_users": online_users,
            "resource_users": resource_owners,
            "top_processes": top_processes,
            "recent_logins": recent_logins,
        }
