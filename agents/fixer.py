from __future__ import annotations

import re
from pathlib import Path

from agents.base import call_claude, load_prompt
from agents.coder import _parse_file_blocks
from agents.planner import Plan
from logger import log


async def fix(
    project_dir: Path,
    error_output: str,
    plan: Plan,
    attempt: int,
) -> dict[str, str]:
    """Send failing test output + current code to Claude for fixing."""
    system = load_prompt("fixer_system")

    # Read all current project files
    current_files = _read_project_files(project_dir)
    files_section = ""
    for rel_path, content in current_files.items():
        files_section += f"\n===FILE: {rel_path}===\n{content}\n===END_FILE===\n"

    user_msg = f"""Attempt {attempt + 1} to fix failing tests.

Original plan:
- Description: {plan.description}
- Language: {plan.language}
- Framework: {plan.framework or "none"}
- Test command: {plan.test_command}

Current source files:
{files_section}

Test output (FAILING):
```
{error_output}
```

Fix the code so all tests pass. Output only the files that need changes."""

    log.info(f"Requesting fix from Claude (attempt {attempt + 1})...")
    raw = await call_claude(system, user_msg)

    # Check for test_command override
    note_match = re.search(r'===NOTE:.*?test_command should be "(.+?)"', raw)
    if note_match:
        new_test_cmd = note_match.group(1)
        log.info(f"Fixer suggests new test command: {new_test_cmd}")
        plan.test_command = new_test_cmd

    fixed_files = _parse_file_blocks(raw)
    log.info(f"Fixer produced {len(fixed_files)} updated files")

    # Write fixed files to disk
    for rel_path, content in fixed_files.items():
        full_path = project_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")
        log.info(f"  Fixed: {rel_path}")

    return fixed_files


def _read_project_files(project_dir: Path) -> dict[str, str]:
    """Read all text files in the project directory."""
    files = {}
    skip_dirs = {"__pycache__", "node_modules", ".git", "venv", ".venv", ".pytest_cache"}
    skip_exts = {".pyc", ".pyo", ".exe", ".dll", ".so", ".dylib"}

    for path in project_dir.rglob("*"):
        if path.is_dir():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix in skip_exts:
            continue

        rel_path = path.relative_to(project_dir).as_posix()
        try:
            files[rel_path] = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError):
            continue

    return files
