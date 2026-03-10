from __future__ import annotations

import os
import pwd
import re
import shlex
import socket
import subprocess
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import psutil


IGNORED_FS_TYPES = {
    "autofs",
    "binfmt_misc",
    "bpf",
    "cgroup",
    "cgroup2",
    "configfs",
    "debugfs",
    "devpts",
    "devtmpfs",
    "efivarfs",
    "fusectl",
    "hugetlbfs",
    "loop",
    "mqueue",
    "nsfs",
    "overlay",
    "proc",
    "pstore",
    "rpc_pipefs",
    "securityfs",
    "selinuxfs",
    "squashfs",
    "sysfs",
    "tmpfs",
    "tracefs",
}
IGNORED_MOUNT_KEYWORDS = ("docker", "containers", "snap")
NOTEBOOK_PATTERN = re.compile(r"jupyter|ipykernel|tensorboard|notebook", re.IGNORECASE)
SLURM_PATTERN = re.compile(r"\b(srun|sbatch|slurmstepd)\b", re.IGNORECASE)
NON_LOGIN_SHELLS = {"nologin", "false", "sync"}
LOGGER = logging.getLogger("proton.collectors")


@dataclass
class CommandResult:
    ok: bool
    stdout: str
    stderr: str


def run_command(command: list[str], timeout: float = 8) -> CommandResult:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (FileNotFoundError, subprocess.SubprocessError, OSError) as exc:
        LOGGER.warning("Command failed: %s (%s)", shlex.join(command), exc)
        return CommandResult(ok=False, stdout="", stderr=str(exc))
    if completed.returncode != 0:
        LOGGER.warning(
            "Command exited with status %s: %s stderr=%s",
            completed.returncode,
            shlex.join(command),
            completed.stderr.strip(),
        )
    return CommandResult(
        ok=completed.returncode == 0,
        stdout=completed.stdout.strip(),
        stderr=completed.stderr.strip(),
    )


def parse_number(value: str) -> float | None:
    value = value.strip()
    if not value or value.upper() == "[N/A]":
        return None
    try:
        return float(value)
    except ValueError:
        return None


@lru_cache(maxsize=256)
def is_human_account(username: str) -> bool:
    try:
        account = pwd.getpwnam(username)
    except KeyError:
        return False
    shell_name = Path(account.pw_shell or "").name
    if shell_name in NON_LOGIN_SHELLS:
        return False
    return account.pw_uid >= 1000


def read_load_average() -> dict[str, float]:
    one, five, fifteen = os.getloadavg()
    return {"one": round(one, 2), "five": round(five, 2), "fifteen": round(fifteen, 2)}


def collect_cpu_topology(logical_cores: int) -> dict[str, Any]:
    result = run_command(["lscpu", "-p=cpu,socket"], timeout=2)
    if not result.ok or not result.stdout:
        return {
            "socket_count": 0,
            "socket_groups": [],
            "topology_source": "unavailable",
        }

    sockets: dict[int, list[int]] = defaultdict(list)
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = [part.strip() for part in stripped.split(",")]
        if len(parts) != 2:
            continue
        try:
            cpu_id = int(parts[0])
            socket_id = int(parts[1])
        except ValueError:
            continue
        sockets[socket_id].append(cpu_id)

    if not sockets:
        return {
            "socket_count": 0,
            "socket_groups": [],
            "topology_source": "unavailable",
        }

    groups = [
        {
            "socket_id": socket_id,
            "label": f"Socket {socket_id}",
            "cpu_ids": sorted(cpu_ids),
        }
        for socket_id, cpu_ids in sorted(sockets.items())
    ]
    known_cpu_ids = {cpu_id for group in groups for cpu_id in group["cpu_ids"]}
    if len(known_cpu_ids) != logical_cores:
        return {
            "socket_count": len(groups),
            "socket_groups": groups,
            "topology_source": "partial",
        }
    return {
        "socket_count": len(groups),
        "socket_groups": groups,
        "topology_source": "lscpu",
    }


def collect_cpu() -> dict[str, Any]:
    per_core = [round(value, 1) for value in psutil.cpu_percent(interval=0.15, percpu=True)]
    logical_cores = psutil.cpu_count() or len(per_core)
    topology = collect_cpu_topology(logical_cores)
    total = round(psutil.cpu_percent(interval=None), 1)
    return {
        "total_percent": total,
        "per_core_percent": per_core,
        "logical_cores": logical_cores,
        "physical_cores": psutil.cpu_count(logical=False) or 0,
        "load_average": read_load_average(),
        "topology": topology,
    }


def collect_memory() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "total_bytes": vm.total,
        "used_bytes": vm.used,
        "available_bytes": vm.available,
        "percent": round(vm.percent, 1),
        "swap_total_bytes": swap.total,
        "swap_used_bytes": swap.used,
    }


def _read_rotational(device_name: str) -> bool | None:
    rotational_path = Path("/sys/class/block") / device_name / "queue" / "rotational"
    if not rotational_path.exists():
        return None
    try:
        return rotational_path.read_text(encoding="utf-8").strip() == "1"
    except OSError:
        return None


def _base_block_device(device: str) -> str:
    name = Path(device).name
    sys_path = Path("/sys/class/block") / name
    if sys_path.exists():
        parent = sys_path.resolve().parent.name
        if parent != "block":
            return parent
    return re.sub(r"p?\d+$", "", name)


def collect_disks() -> list[dict[str, Any]]:
    disks: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        mountpoint = part.mountpoint
        if mountpoint in seen_mounts:
            continue
        seen_mounts.add(mountpoint)
        if part.fstype in IGNORED_FS_TYPES:
            continue
        if any(keyword in mountpoint for keyword in IGNORED_MOUNT_KEYWORDS):
            continue
        if not part.device.startswith("/dev/"):
            continue
        try:
            usage = psutil.disk_usage(mountpoint)
        except OSError:
            continue
        base_device = _base_block_device(part.device)
        rotational = _read_rotational(base_device)
        disks.append(
            {
                "device": part.device,
                "mountpoint": mountpoint,
                "fstype": part.fstype,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "percent": round(usage.percent, 1),
                "kind": "hdd" if rotational else "ssd",
            }
        )
    disks.sort(key=lambda item: (item["kind"], item["mountpoint"]))
    return disks


def _safe_datetime(value: str, fmt: str) -> str:
    try:
        return datetime.strptime(value, fmt).isoformat()
    except ValueError:
        return value


def collect_online_users() -> list[dict[str, Any]]:
    result = run_command(["who"], timeout=2)
    if not result.ok or not result.stdout:
        return []
    sessions: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        username = parts[0]
        terminal = parts[1]
        login_time = " ".join(parts[2:4])
        host = ""
        if len(parts) > 4:
            host = parts[4].strip("()")
        sessions.append(
            {
                "username": username,
                "terminal": terminal,
                "login_time": _safe_datetime(login_time, "%Y-%m-%d %H:%M"),
                "host": host,
            }
        )
    return sessions


def collect_recent_logins(limit: int = 20) -> list[dict[str, Any]]:
    result = run_command(["last", "-w", "-n", str(limit)], timeout=3)
    if not result.ok or not result.stdout:
        return []
    rows: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("wtmp begins"):
            continue
        if stripped.startswith("reboot"):
            continue
        parts = stripped.split()
        if len(parts) < 8:
            continue
        username = parts[0]
        terminal = parts[1]
        host = parts[2]
        login_text = " ".join(parts[3:8])
        rows.append(
            {
                "username": username,
                "terminal": terminal,
                "host": host,
                "login_time_text": login_text,
            }
        )
    return rows[:limit]


def collect_processes() -> list[dict[str, Any]]:
    result = run_command(
        ["ps", "-eo", "user:32,pid,pcpu,rss,tty,comm,args", "--no-headers"],
        timeout=3,
    )
    if not result.ok or not result.stdout:
        return []
    processes: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 7:
            continue
        username, pid, pcpu, rss, tty, comm, args = parts
        try:
            processes.append(
                {
                    "username": username,
                    "pid": int(pid),
                    "cpu_percent": float(pcpu),
                    "rss_bytes": int(rss) * 1024,
                    "tty": tty,
                    "command": comm,
                    "args": args,
                }
            )
        except ValueError:
            continue
    return processes


def collect_slurm_jobs() -> dict[str, Any]:
    result = run_command(
        ["squeue", "-h", "-o", "%i|%u|%T|%M|%R|%j"],
        timeout=2,
    )
    jobs: list[dict[str, str]] = []
    error = None if result.ok else (result.stderr or "squeue unavailable")
    if result.ok and result.stdout:
        for line in result.stdout.splitlines():
            parts = line.split("|", 5)
            if len(parts) != 6:
                continue
            job_id, user, state, runtime, reason, name = parts
            jobs.append(
                {
                    "job_id": job_id,
                    "username": user,
                    "state": state,
                    "runtime": runtime,
                    "reason": reason,
                    "name": name,
                }
            )
    return {"jobs": jobs, "error": error}


def _pid_to_username(processes: list[dict[str, Any]]) -> dict[int, str]:
    return {item["pid"]: item["username"] for item in processes}


def collect_gpu(processes: list[dict[str, Any]]) -> dict[str, Any]:
    gpu_result = run_command(
        [
            "nvidia-smi",
            "--query-gpu=index,uuid,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
            "--format=csv,noheader,nounits",
        ],
        timeout=3,
    )
    apps_result = run_command(
        [
            "nvidia-smi",
            "--query-compute-apps=gpu_uuid,pid,process_name,used_gpu_memory",
            "--format=csv,noheader,nounits",
        ],
        timeout=3,
    )
    if not gpu_result.ok:
        return {"gpus": [], "user_memory": {}, "error": gpu_result.stderr or "nvidia-smi unavailable"}

    pid_user = _pid_to_username(processes)
    gpu_items: list[dict[str, Any]] = []
    by_uuid: dict[str, dict[str, Any]] = {}
    for line in gpu_result.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 9:
            continue
        index, uuid, name, util, mem_used, mem_total, temp, power_draw, power_limit = parts
        item = {
            "index": int(index),
            "uuid": uuid,
            "name": name,
            "utilization_percent": parse_number(util),
            "memory_used_mb": parse_number(mem_used),
            "memory_total_mb": parse_number(mem_total),
            "temperature_c": parse_number(temp),
            "power_draw_w": parse_number(power_draw),
            "power_limit_w": parse_number(power_limit),
            "users": defaultdict(float),
        }
        gpu_items.append(item)
        by_uuid[uuid] = item

    if apps_result.ok and apps_result.stdout:
        for line in apps_result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) != 4:
                continue
            gpu_uuid, pid, _proc_name, used_mem = parts
            try:
                pid_int = int(pid)
            except ValueError:
                continue
            username = pid_user.get(pid_int)
            if not username:
                continue
            gpu = by_uuid.get(gpu_uuid)
            if not gpu:
                continue
            gpu["users"][username] += parse_number(used_mem) or 0.0

    user_memory: dict[str, float] = defaultdict(float)
    normalized_gpus: list[dict[str, Any]] = []
    for item in sorted(gpu_items, key=lambda value: value["index"]):
        users = [
            {"username": username, "memory_mb": round(memory_mb, 1)}
            for username, memory_mb in sorted(item["users"].items(), key=lambda pair: (-pair[1], pair[0]))
        ]
        for user in users:
            user_memory[user["username"]] += user["memory_mb"]
        item["users"] = users
        normalized_gpus.append(item)
    return {
        "gpus": normalized_gpus,
        "user_memory": {user: round(memory, 1) for user, memory in user_memory.items()},
        "error": None if gpu_result.ok else gpu_result.stderr,
    }


def collect_identity() -> dict[str, str]:
    return {"hostname": socket.gethostname()}


def summarize_users(
    processes: list[dict[str, Any]],
    online_sessions: list[dict[str, Any]],
    slurm_jobs: list[dict[str, str]],
    gpu_user_memory: dict[str, float],
) -> dict[str, Any]:
    online_by_user = Counter(session["username"] for session in online_sessions)
    online_login_times: dict[str, list[str]] = defaultdict(list)
    for session in online_sessions:
        online_login_times[session["username"]].append(session["login_time"])

    slurm_by_user: dict[str, list[dict[str, str]]] = defaultdict(list)
    for job in slurm_jobs:
        slurm_by_user[job["username"]].append(job)

    usage_by_user: dict[str, dict[str, Any]] = {}
    for proc in processes:
        user = proc["username"]
        usage = usage_by_user.setdefault(
            user,
            {
                "username": user,
                "cpu_percent": 0.0,
                "memory_bytes": 0,
                "process_count": 0,
                "online": False,
                "session_count": 0,
                "login_times": [],
                "task_types": set(),
                "slurm_jobs": [],
                "gpu_memory_mb": 0.0,
                "gpu_count": 0,
            },
        )
        usage["cpu_percent"] += proc["cpu_percent"]
        usage["memory_bytes"] += proc["rss_bytes"]
        usage["process_count"] += 1
        if NOTEBOOK_PATTERN.search(proc["args"]):
            usage["task_types"].add("notebook")
        elif SLURM_PATTERN.search(proc["args"]):
            usage["task_types"].add("slurm")
        elif proc["tty"] != "?":
            usage["task_types"].add("interactive")

    for user, usage in usage_by_user.items():
        usage["online"] = user in online_by_user
        usage["session_count"] = online_by_user.get(user, 0)
        usage["login_times"] = sorted(online_login_times.get(user, []))
        usage["slurm_jobs"] = slurm_by_user.get(user, [])[:10]
        usage["has_more_slurm_jobs"] = len(slurm_by_user.get(user, [])) > 10
        usage["gpu_memory_mb"] = round(gpu_user_memory.get(user, 0.0), 1)
        usage["task_types"] = sorted(usage["task_types"] | ({"slurm"} if slurm_by_user.get(user) else set()))

    for user, jobs in slurm_by_user.items():
        usage = usage_by_user.setdefault(
            user,
            {
                "username": user,
                "cpu_percent": 0.0,
                "memory_bytes": 0,
                "process_count": 0,
                "online": user in online_by_user,
                "session_count": online_by_user.get(user, 0),
                "login_times": sorted(online_login_times.get(user, [])),
                "task_types": ["slurm"],
                "slurm_jobs": jobs[:10],
                "has_more_slurm_jobs": len(jobs) > 10,
                "gpu_memory_mb": round(gpu_user_memory.get(user, 0.0), 1),
                "gpu_count": 0,
            },
        )
        if "slurm" not in usage["task_types"]:
            usage["task_types"].append("slurm")

    return usage_by_user


def classify_gpu_counts(users: dict[str, dict[str, Any]], gpus: list[dict[str, Any]]) -> None:
    for gpu in gpus:
        for user in gpu.get("users", []):
            username = user["username"]
            if username in users:
                users[username]["gpu_count"] += 1


def build_resource_owners(users: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    resource_users = [
        {
            **usage,
            "cpu_percent": round(usage["cpu_percent"], 1),
        }
        for usage in users.values()
        if is_human_account(usage["username"])
        if usage["cpu_percent"] > 0 or usage["memory_bytes"] > 0 or usage["gpu_memory_mb"] > 0 or usage["slurm_jobs"]
    ]
    resource_users.sort(
        key=lambda item: (-item["gpu_memory_mb"], -item["memory_bytes"], -item["cpu_percent"], item["username"])
    )
    return resource_users
