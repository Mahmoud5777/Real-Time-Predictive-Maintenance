from scheduler.task_registry import TaskRegistry, normalize_fog_id


def create_task(task_id, priority="MEDIUM", retry_safe=False):
    return {
        "task_id": task_id,
        "task_type": "DATA_PREPROCESSING",
        "priority": priority,
        "payload": {},
        "retry_safe": retry_safe,
    }


def test_claim_tasks_for_recovery():
    registry = TaskRegistry()
    registry.register_task(create_task("task-001"), "fog-a", "fog-b")
    registry.register_task(create_task("task-002"), "fog-a", "fog-b")
    registry.register_task(create_task("task-003"), "fog-a", "fog-c")
    claimed = registry.claim_tasks_for_recovery("fog-b")
    assert len(claimed) == 2
    assert all(t["status"] == "RECOVERING" for t in claimed)
    assert all(t["destination_fog"] == "fog-b" for t in claimed)


def test_prevent_duplicate_recovery_claims():
    registry = TaskRegistry()
    registry.register_task(create_task("task-004"), "fog-a", "fog-b")
    assert len(registry.claim_tasks_for_recovery("fog-b")) == 1
    assert len(registry.claim_tasks_for_recovery("fog-b")) == 0


def test_claim_only_unfinished_tasks():
    registry = TaskRegistry()
    registry.register_task(create_task("task-005"), "fog-a", "fog-b")
    registry.register_task(create_task("task-006"), "fog-a", "fog-b")
    registry.update_task_status("task-006", "COMPLETED")
    claimed = registry.claim_tasks_for_recovery("fog-b")
    assert len(claimed) == 1
    assert claimed[0]["task_id"] == "task-005"


def test_release_recovery_claim_restores_previous_status():
    registry = TaskRegistry()
    registry.register_task(create_task("task-007"), "fog-a", "fog-b")
    registry.update_task_status("task-007", "RUNNING")
    assert len(registry.claim_tasks_for_recovery("fog-b")) == 1
    assert registry.release_recovery_claim("task-007") is True
    task = registry.get_task("task-007")
    assert task["status"] == "RUNNING"
    assert "recovery_previous_status" not in task


def test_release_recovery_claim_only_once():
    registry = TaskRegistry()
    registry.register_task(create_task("task-008"), "fog-a", "fog-b")
    registry.claim_tasks_for_recovery("fog-b")
    assert registry.release_recovery_claim("task-008") is True
    assert registry.release_recovery_claim("task-008") is False


def test_update_destination_clears_recovery_metadata():
    registry = TaskRegistry()
    registry.register_task(create_task("task-009"), "fog-a", "fog-b")
    registry.claim_tasks_for_recovery("fog-b")
    assert registry.update_destination("task-009", "fog-c") is True
    task = registry.get_task("task-009")
    assert task["destination_fog"] == "fog-c"
    assert task["status"] == "RECOVERED"
    assert task["attempts"] == 2
    assert "recovery_previous_status" not in task


def test_completed_task_cannot_return_to_running():
    registry = TaskRegistry()
    registry.register_task(create_task("task-010"), "fog-a", "fog-b")
    assert registry.update_task_status("task-010", "COMPLETED") is True
    assert registry.update_task_status("task-010", "RUNNING") is False
    assert registry.get_task("task-010")["status"] == "COMPLETED"


def test_failed_task_cannot_return_to_running_without_recovery_claim():
    registry = TaskRegistry()
    registry.register_task(create_task("task-011"), "fog-a", "fog-b")
    assert registry.update_task_status("task-011", "FAILED") is True
    assert registry.update_task_status("task-011", "RUNNING") is False
    assert registry.get_task("task-011")["status"] == "FAILED"


def test_repeated_terminal_status_is_accepted():
    registry = TaskRegistry()
    registry.register_task(create_task("task-012"), "fog-a", "fog-b")
    assert registry.update_task_status("task-012", "COMPLETED") is True
    assert registry.update_task_status("task-012", "COMPLETED") is True


def test_ignore_event_from_previous_fog_destination():
    registry = TaskRegistry()
    registry.register_task(create_task("task-013"), "fog-a", "fog-b")
    assert registry.update_task_status("task-013", "COMPLETED", destination_fog="fog-a") is False
    assert registry.get_task("task-013")["status"] == "PENDING"


def test_accept_event_from_current_fog_destination():
    registry = TaskRegistry()
    registry.register_task(create_task("task-014"), "fog-a", "fog-b")
    assert registry.update_task_status("task-014", "COMPLETED", destination_fog="fog-b") is True
    assert registry.get_task("task-014")["status"] == "COMPLETED"


def test_fog_id_normalization_variants():
    assert normalize_fog_id("fog-b") == "fog-b"
    assert normalize_fog_id("FOG_B") == "fog-b"
    assert normalize_fog_id("Fog B") == "fog-b"
    assert normalize_fog_id("B") == "fog-b"


def test_register_and_claim_with_uppercase_id():
    registry = TaskRegistry()
    registry.register_task(create_task("task-015"), "FOG_A", "FOG_B")
    claimed = registry.claim_tasks_for_recovery("fog-b")
    assert len(claimed) == 1
    assert claimed[0]["destination_fog"] == "fog-b"


def test_failed_task_recovered_only_if_retry_safe():
    registry = TaskRegistry()
    registry.register_task(create_task("unsafe-failed", retry_safe=False), "fog-a", "fog-b")
    registry.register_task(create_task("safe-failed", retry_safe=True), "fog-a", "fog-b")
    registry.update_task_status("unsafe-failed", "FAILED")
    registry.update_task_status("safe-failed", "FAILED")
    claimed = registry.claim_tasks_for_recovery("FOG_B")
    assert [x["task_id"] for x in claimed] == ["safe-failed"]


def test_retry_safe_failed_claim_release_restores_failed_status():
    registry = TaskRegistry()
    registry.register_task(create_task("failed-release", retry_safe=True), "fog-a", "fog-b")
    registry.update_task_status("failed-release", "FAILED")
    registry.claim_tasks_for_recovery("fog-b")
    assert registry.release_recovery_claim("failed-release")
    assert registry.get_task("failed-release")["status"] == "FAILED"
