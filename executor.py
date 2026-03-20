from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from agents import planner, coder, fixer
from config import config
from logger import log
from parsers.input_parser import parse_file, parse_text
from runner.test_runner import run_tests, run_setup
from task_queue import Task, TaskResult, TaskSource


def _resolve_project_dir(task: Task) -> tuple[Path, Path | None]:
    """Determine the project directory and existing project path.

    Returns (project_dir, existing_project_or_None).
    - If task.target_project is set and exists, we update in-place.
    - Otherwise, create a new project directory.
    """
    if task.target_project and task.target_project.exists():
        log.info(f"UPDATE mode: targeting existing project at {task.target_project}")
        return task.target_project, task.target_project

    project_dir = config.projects_dir / task.id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir, None


async def execute_task(task: Task) -> TaskResult:
    """Execute the full pipeline: parse -> plan -> code -> test -> fix loop."""
    log.info(f"{'='*60}")
    log.info(f"Starting task: {task.id}")
    log.info(f"Source: {task.source.value}")
    if task.target_project:
        log.info(f"Target project: {task.target_project}")
    log.info(f"{'='*60}")

    try:
        # Phase 1: Parse input
        if task.source_path and task.source_path.exists():
            parsed = parse_file(task.source_path)
        elif task.source_text:
            parsed = parse_text(task.source_text, task.metadata.get("source_name", "unknown"))
        else:
            return TaskResult(
                task_id=task.id,
                status="error",
                last_error="No input: neither source_path nor source_text provided",
            )

        # Phase 2: Resolve project directory
        project_dir, existing_project = _resolve_project_dir(task)

        # Phase 3: Create plan (with existing code context if updating)
        plan = await planner.create_plan(parsed, existing_project=existing_project)

        # Save plan metadata
        _save_meta(project_dir, task, plan)

        # Phase 4: Generate code (coder receives existing files for modify actions)
        await coder.generate(plan, project_dir)

        # Phase 5: Setup (install dependencies)
        if plan.setup_commands:
            setup_ok = await run_setup(project_dir, plan.setup_commands)
            if not setup_ok:
                log.warning("Setup commands failed, proceeding to test anyway...")

        # Phase 6: Test-Fix loop
        for attempt in range(config.max_retries):
            result = await run_tests(project_dir, plan.test_command)

            if result.passed:
                log.info(f"Task {task.id} SUCCEEDED after {attempt + 1} attempt(s)")
                _update_meta(project_dir, "success", attempt + 1)
                return TaskResult(
                    task_id=task.id,
                    status="success",
                    attempts=attempt + 1,
                    project_dir=project_dir,
                )

            if attempt < config.max_retries - 1:
                log.info(f"Attempt {attempt + 1} failed, asking Claude to fix...")
                await fixer.fix(project_dir, result.output, plan, attempt)

        # All retries exhausted
        log.warning(f"Task {task.id} FAILED after {config.max_retries} attempts")
        _update_meta(project_dir, "failed_max_retries", config.max_retries)
        return TaskResult(
            task_id=task.id,
            status="failed_max_retries",
            attempts=config.max_retries,
            last_error=result.output[-2000:] if result.output else "",
            project_dir=project_dir,
        )

    except Exception as e:
        log.error(f"Task {task.id} errored: {e}", exc_info=True)
        return TaskResult(
            task_id=task.id,
            status="error",
            last_error=str(e),
        )


def _save_meta(project_dir: Path, task: Task, plan) -> None:
    """Save task metadata to .agent-meta.json in the project directory."""
    meta_path = project_dir / ".agent-meta.json"

    # Preserve history if updating an existing project
    history = []
    if meta_path.exists():
        old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        history = old_meta.get("history", [])
        # Archive the previous run
        history.append({
            "task_id": old_meta.get("task_id"),
            "description": old_meta.get("plan", {}).get("description"),
            "status": old_meta.get("status"),
            "completed_at": old_meta.get("completed_at"),
        })

    meta = {
        "task_id": task.id,
        "source": task.source.value,
        "mode": plan.mode,
        "created_at": task.created_at.isoformat(),
        "plan": {
            "description": plan.description,
            "language": plan.language,
            "framework": plan.framework,
            "test_command": plan.test_command,
        },
        "status": "in_progress",
        "attempts": 0,
        "history": history,
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def _update_meta(project_dir: Path, status: str, attempts: int) -> None:
    """Update the status in .agent-meta.json."""
    meta_path = project_dir / ".agent-meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    else:
        meta = {}
    meta["status"] = status
    meta["attempts"] = attempts
    meta["completed_at"] = datetime.now(timezone.utc).isoformat()
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


async def log_result(result: TaskResult) -> None:
    """Append task result to the task log file."""
    config.projects_dir.mkdir(parents=True, exist_ok=True)
    log_file = Path(__file__).parent / "data" / "task_log.jsonl"
    log_file.parent.mkdir(parents=True, exist_ok=True)

    entry = {
        "task_id": result.task_id,
        "status": result.status,
        "attempts": result.attempts,
        "project_dir": str(result.project_dir) if result.project_dir else None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if result.last_error:
        entry["last_error"] = result.last_error[:500]

    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
