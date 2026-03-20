from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional


class TaskSource(Enum):
    FOLDER = "folder"
    GITHUB = "github"
    CLI = "cli"


class TaskStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    FAILED = "failed"


@dataclass
class Task:
    source: TaskSource
    source_path: Optional[Path] = None
    source_text: Optional[str] = None
    target_project: Optional[Path] = None  # If set, update this existing project instead of creating new
    metadata: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: f"task-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}")
    status: TaskStatus = TaskStatus.PENDING
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class TaskResult:
    task_id: str
    status: str  # "success" | "failed_max_retries" | "error"
    attempts: int = 0
    last_error: str = ""
    project_dir: Optional[Path] = None
