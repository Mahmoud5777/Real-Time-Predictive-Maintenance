from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock


def normalize_fog_id(value: str | None) -> str | None:
    """Canonicalize Fog IDs (fog-b, FOG_B, Fog B) to fog-b."""
    if value is None:
        return None
    normalized = str(value).strip().lower().replace("_", "-").replace(" ", "-")
    while "--" in normalized:
        normalized = normalized.replace("--", "-")
    if normalized.startswith("fog-"):
        suffix = normalized[4:]
        if suffix in {"a", "b", "c"}:
            return f"fog-{suffix}"
    if normalized in {"a", "b", "c"}:
        return f"fog-{normalized}"
    return normalized


class TaskRegistry:
    """Central registry for tracking distributed Fog tasks."""

    def __init__(self):
        self._lock = Lock()
        self._tasks = {}

    def register_task(self, task: dict, source_fog: str, destination_fog: str) -> None:
        task_id = task["task_id"]
        with self._lock:
            now = datetime.now(timezone.utc).isoformat()
            self._tasks[task_id] = {
                "task_id": task_id,
                "task": deepcopy(task),
                "source_fog": normalize_fog_id(source_fog),
                "destination_fog": normalize_fog_id(destination_fog),
                "status": "PENDING",
                "attempts": 1,
                "created_at": now,
                "updated_at": now,
            }

    def update_task_status(self, task_id: str, status: str, destination_fog: str | None = None) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return False
            if destination_fog is not None and normalize_fog_id(destination_fog) != normalize_fog_id(task["destination_fog"]):
                return False
            current_status = task["status"]
            terminal_statuses = {"COMPLETED", "FAILED"}
            if current_status in terminal_statuses:
                return current_status == status
            task["status"] = status
            task["updated_at"] = datetime.now(timezone.utc).isoformat()
            return True

    def update_destination(self, task_id: str, destination_fog: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None or task.get("status") != "RECOVERING":
                return False
            task["destination_fog"] = normalize_fog_id(destination_fog)
            task["status"] = "RECOVERED"
            task["attempts"] += 1
            task["updated_at"] = datetime.now(timezone.utc).isoformat()
            task.pop("recovery_previous_status", None)
            return True

    def get_task(self, task_id: str):
        with self._lock:
            task = self._tasks.get(task_id)
            return deepcopy(task) if task else None

    def get_all_tasks(self) -> list[dict]:
        with self._lock:
            return deepcopy(list(self._tasks.values()))

    def get_node_tasks(self, fog_id: str, statuses: tuple = ("PENDING", "ACCEPTED", "RUNNING")) -> list[dict]:
        target = normalize_fog_id(fog_id)
        with self._lock:
            return [
                deepcopy(task) for task in self._tasks.values()
                if normalize_fog_id(task["destination_fog"]) == target and task["status"] in statuses
            ]

    def claim_tasks_for_recovery(self, fog_id: str) -> list[dict]:
        """Atomically claim unfinished work and only explicitly retry-safe FAILED work."""
        target = normalize_fog_id(fog_id)
        recoverable = {"PENDING", "ACCEPTED", "RUNNING"}
        claimed = []
        with self._lock:
            for task in self._tasks.values():
                if normalize_fog_id(task["destination_fog"]) != target:
                    continue
                status = task["status"]
                retry_safe_failed = status == "FAILED" and bool(task["task"].get("retry_safe", False))
                if status not in recoverable and not retry_safe_failed:
                    continue
                task["recovery_previous_status"] = status
                task["status"] = "RECOVERING"
                task["updated_at"] = datetime.now(timezone.utc).isoformat()
                claimed.append(deepcopy(task))
        return claimed

    def release_recovery_claim(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None or task["status"] != "RECOVERING":
                return False
            previous_status = task.pop("recovery_previous_status", "PENDING")
            task["status"] = previous_status
            task["updated_at"] = datetime.now(timezone.utc).isoformat()
            return True
