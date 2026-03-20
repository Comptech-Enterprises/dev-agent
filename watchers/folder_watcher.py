from __future__ import annotations

import asyncio
from pathlib import Path

from watchdog.events import FileSystemEventHandler, FileCreatedEvent
from watchdog.observers import Observer

from config import config
from logger import log
from task_queue import Task, TaskSource


class _InboxHandler(FileSystemEventHandler):
    """Watchdog handler that enqueues new files dropped into the inbox folder.

    Convention:
    - agent-inbox/spec.md          -> new project
    - agent-inbox/my-app/update.md -> update existing "my-app" project in agent-projects/
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        super().__init__()
        self._loop = loop
        self._queue = queue
        self._debounce: dict[str, asyncio.TimerHandle] = {}

    def on_created(self, event: FileCreatedEvent) -> None:
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.name.startswith(".") or path.name.startswith("~"):
            return

        key = str(path)
        if key in self._debounce:
            self._debounce[key].cancel()
        self._debounce[key] = self._loop.call_later(2.0, self._enqueue, path)

    def on_modified(self, event) -> None:
        if not event.is_directory:
            self.on_created(event)

    def _enqueue(self, path: Path) -> None:
        if not path.exists():
            return

        inbox = config.inbox_dir

        # Determine if this file is inside a project subfolder
        # e.g., agent-inbox/my-app/feature.md -> target_project = agent-projects/my-app
        relative = path.relative_to(inbox)
        parts = relative.parts

        target_project = None
        if len(parts) > 1:
            # File is inside a subfolder — treat subfolder name as project name
            project_name = parts[0]
            # Search for matching project in agent-projects/
            target_project = _find_existing_project(project_name)
            if target_project:
                log.info(f"Subfolder '{project_name}' matched project: {target_project}")
            else:
                log.warning(
                    f"Subfolder '{project_name}' has no matching project in {config.projects_dir}. "
                    f"Creating new project."
                )

        task = Task(
            source=TaskSource.FOLDER,
            source_path=path,
            target_project=target_project,
            metadata={"original_name": path.name},
        )
        log.info(f"New file in inbox: {path.name} -> task {task.id}"
                 + (f" (updating {target_project.name})" if target_project else " (new project)"))
        self._loop.call_soon_threadsafe(self._queue.put_nowait, task)


def _find_existing_project(name: str) -> Path | None:
    """Find an existing project directory that matches the given name.

    Searches agent-projects/ for:
    1. Exact directory name match (e.g., "my-app")
    2. A task directory whose .agent-meta.json mentions this name
    """
    projects_dir = config.projects_dir
    if not projects_dir.exists():
        return None

    # First: check for a directly named directory
    direct = projects_dir / name
    if direct.exists() and direct.is_dir():
        return direct

    # Second: scan task directories for a matching name in metadata or folder name suffix
    # e.g., task-20260320-201710-fa7edb might be nicknamed "calculator"
    for d in sorted(projects_dir.iterdir(), reverse=True):  # newest first
        if not d.is_dir():
            continue
        meta_path = d / ".agent-meta.json"
        if meta_path.exists():
            try:
                import json
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                desc = meta.get("plan", {}).get("description", "").lower()
                if name.lower() in desc:
                    return d
            except Exception:
                continue

    return None


class FolderWatcher:
    """Watches the inbox folder for new files and enqueues tasks."""

    def __init__(self, queue: asyncio.Queue):
        self._queue = queue
        self._observer: Observer | None = None

    async def start(self) -> None:
        inbox = config.inbox_dir
        inbox.mkdir(parents=True, exist_ok=True)

        loop = asyncio.get_running_loop()
        handler = _InboxHandler(loop, self._queue)

        self._observer = Observer()
        self._observer.schedule(handler, str(inbox), recursive=True)  # recursive for subfolders
        self._observer.daemon = True
        self._observer.start()
        log.info(f"Folder watcher started: {inbox}")

        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            self.stop()

    def stop(self) -> None:
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            log.info("Folder watcher stopped")
