from __future__ import annotations

import re
from pathlib import Path

from agents.base import call_claude, load_prompt
from agents.planner import Plan
from logger import log


async def generate(plan: Plan, project_dir: Path) -> dict[str, str]:
    """Generate source code files from the plan. Returns {relative_path: content}.

    For update mode, passes existing file contents so Claude can integrate changes.
    """
    system = load_prompt("coder_system")

    # Separate files by action
    files_to_produce = [f for f in (plan.files + plan.test_files) if f.action != "keep"]
    files_kept = [f for f in (plan.files + plan.test_files) if f.action == "keep"]

    if not files_to_produce:
        log.info("No files to create or modify.")
        return {}

    file_list = "\n".join(
        f"  - [{f.action.upper()}] {f.path}: {f.description}" for f in files_to_produce
    )

    # Build context for existing files that need modification
    existing_context = ""
    if plan.mode == "update":
        modify_files = [f for f in files_to_produce if f.action == "modify"]
        if modify_files:
            existing_context = "\n\nCurrent contents of files to MODIFY:\n"
            for f in modify_files:
                full_path = project_dir / f.path
                if full_path.exists():
                    content = full_path.read_text(encoding="utf-8")
                    existing_context += f"\n===CURRENT: {f.path}===\n{content}\n===END_CURRENT===\n"

        # Also show kept files for reference (so coder knows what already exists)
        if files_kept:
            existing_context += "\n\nExisting files (DO NOT output these, they are unchanged):\n"
            for f in files_kept:
                existing_context += f"  - {f.path}: {f.description}\n"

    user_msg = f"""Implementation Plan:
- Mode: {plan.mode}
- Description: {plan.description}
- Language: {plan.language}
- Framework: {plan.framework or "none"}
- Test command: {plan.test_command}
- Setup commands: {', '.join(plan.setup_commands) if plan.setup_commands else 'none'}
- Notes: {plan.notes or 'none'}

Files to produce (ONLY these):
{file_list}
{existing_context}
Implementation order: {' -> '.join(plan.implementation_order) if plan.implementation_order else 'any order'}

Produce ONLY the files listed above using the ===FILE: path=== / ===END_FILE=== format.
For MODIFY files: output the COMPLETE updated file with your changes integrated into the existing code."""

    log.info("Requesting code generation from Claude...")
    raw = await call_claude(system, user_msg)

    files = _parse_file_blocks(raw)
    log.info(f"Generated {len(files)} files")

    # Write files to disk
    for rel_path, content in files.items():
        full_path = project_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")
        log.info(f"  Wrote: {rel_path}")

    return files


def _parse_file_blocks(raw: str) -> dict[str, str]:
    """Parse ===FILE: path=== ... ===END_FILE=== blocks from Claude's output."""
    files = {}
    pattern = r"===FILE:\s*(.+?)===\s*\n(.*?)\n\s*===END_FILE==="
    matches = re.findall(pattern, raw, re.DOTALL)

    for path, content in matches:
        path = path.strip()
        content = content.strip("\n")
        files[path] = content

    return files
