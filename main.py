"""
Dev Agent — Autonomous software development agent.

Watches for tasks (file drops in inbox + GitHub issues), plans, codes,
tests, and fixes autonomously using Claude Code CLI as the AI brain.

Usage:
    python main.py                              # Start watching for tasks
    python main.py --run FILE                   # Run a single task from a file (new project)
    python main.py --run FILE --project DIR     # Run a task that updates an existing project
    python main.py --run-text "..."             # Run a single task from text
"""
from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).parent))

from config import config
from executor import execute_task, log_result
from logger import log
from task_queue import Task, TaskSource
from watchers.folder_watcher import FolderWatcher
from watchers.github_watcher import GitHubWatcher


async def run_single(task: Task) -> None:
    """Execute a single task and print the result."""
    result = await execute_task(task)
    await log_result(result)

    if result.status == "success":
        log.info(f"Task completed successfully! Project at: {result.project_dir}")
    else:
        log.error(f"Task failed: {result.status}")
        if result.last_error:
            log.error(f"Last error:\n{result.last_error[:500]}")


async def run_daemon() -> None:
    """Start watchers and process tasks as they arrive."""
    queue: asyncio.Queue = asyncio.Queue()

    folder_watcher = FolderWatcher(queue)
    github_watcher = GitHubWatcher(queue)

    # Start watchers as background tasks
    watcher_tasks = [
        asyncio.create_task(folder_watcher.start()),
        asyncio.create_task(github_watcher.start()),
    ]

    log.info("=" * 60)
    log.info("Dev Agent is running")
    log.info(f"  Inbox folder: {config.inbox_dir}")
    log.info(f"  Projects dir: {config.projects_dir}")
    if config.github_repos:
        log.info(f"  Watching GitHub repos: {config.github_repos}")
    log.info("Drop a spec file into the inbox folder to start a task.")
    log.info("Press Ctrl+C to stop.")
    log.info("=" * 60)

    try:
        while True:
            task = await queue.get()
            log.info(f"Dequeued task: {task.id}")
            result = await execute_task(task)
            await log_result(result)

            if result.status == "success":
                log.info(f"Task {task.id} done! -> {result.project_dir}")
            else:
                log.warning(f"Task {task.id} ended: {result.status}")
            queue.task_done()

    except asyncio.CancelledError:
        pass
    finally:
        for t in watcher_tasks:
            t.cancel()
        await asyncio.gather(*watcher_tasks, return_exceptions=True)
        log.info("Dev Agent stopped.")


def _handle_shutdown(loop: asyncio.AbstractEventLoop) -> None:
    """Cancel all running tasks on Ctrl+C."""
    for task in asyncio.all_tasks(loop):
        task.cancel()


def run() -> None:
    parser = argparse.ArgumentParser(description="Dev Agent — Autonomous development agent")
    parser.add_argument("--run", type=str, help="Run a single task from a file path")
    parser.add_argument("--run-text", type=str, help="Run a single task from inline text")
    parser.add_argument("--project", type=str, help="Path to existing project to update (used with --run or --run-text)")
    args = parser.parse_args()

    target = Path(args.project) if args.project else None
    if target and not target.exists():
        print(f"Error: project directory not found: {target}")
        sys.exit(1)

    if args.run:
        path = Path(args.run)
        if not path.exists():
            print(f"Error: file not found: {path}")
            sys.exit(1)
        task = Task(source=TaskSource.CLI, source_path=path, target_project=target)
        asyncio.run(run_single(task))
    elif args.run_text:
        task = Task(source=TaskSource.CLI, source_text=args.run_text, target_project=target)
        asyncio.run(run_single(task))
    else:
        # Daemon mode — watch for tasks
        loop = asyncio.new_event_loop()
        # Graceful shutdown on Ctrl+C (Windows-compatible)
        try:
            loop.run_until_complete(run_daemon())
        except KeyboardInterrupt:
            log.info("Shutting down...")
            _handle_shutdown(loop)
            loop.run_until_complete(asyncio.gather(*asyncio.all_tasks(loop), return_exceptions=True))
        finally:
            loop.close()


if __name__ == "__main__":
    run()
