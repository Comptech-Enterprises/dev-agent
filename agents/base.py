from __future__ import annotations

import asyncio
import json
import shlex
import tempfile
from pathlib import Path

from config import config
from logger import log


async def call_claude(
    system_prompt: str,
    user_message: str,
    work_dir: str | Path | None = None,
    max_retries: int = 2,
) -> str:
    """Call Claude Code CLI in print mode and return the text response.

    Writes prompts to temp files to avoid shell escaping issues on Windows.
    Pipes user message via stdin using shell redirection.
    """
    work_dir = str(work_dir) if work_dir else None

    for attempt in range(max_retries + 1):
        sys_file_path = None
        user_file_path = None
        try:
            # Write system prompt and user message to temp files
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                f.write(system_prompt)
                sys_file_path = f.name

            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                f.write(user_message)
                user_file_path = f.name

            # Build combined prompt: system context + user message
            # Pass everything as a single user prompt to avoid --system-prompt escaping
            combined = f"""[SYSTEM INSTRUCTIONS — follow these strictly]\n{system_prompt}\n\n[USER REQUEST]\n{user_message}"""

            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                f.write(combined)
                combined_path = f.name

            # Use shell to pipe the combined prompt file
            # Windows-compatible: use type instead of cat
            cmd = (
                f'type "{combined_path}" | '
                f'claude -p '
                f'--model {config.claude_model} '
                f'--output-format json '
                f'--dangerously-skip-permissions '
                f'--no-session-persistence'
            )

            log.info(f"Calling Claude CLI (attempt {attempt + 1})...")

            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=work_dir,
            )

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=300,
            )

            # Clean up
            for p in [sys_file_path, user_file_path, combined_path]:
                if p:
                    Path(p).unlink(missing_ok=True)

            if proc.returncode != 0:
                err = stderr.decode("utf-8", errors="replace")
                out = stdout.decode("utf-8", errors="replace")
                err_msg = (err or out)[:300]
                if attempt < max_retries:
                    log.warning(f"Claude CLI failed (exit {proc.returncode}): {err_msg}")
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"Claude CLI failed (exit {proc.returncode}): {err_msg}")

            raw_output = stdout.decode("utf-8", errors="replace").strip()

            # Parse JSON output — extract the result text
            try:
                data = json.loads(raw_output)
                return data.get("result", raw_output)
            except json.JSONDecodeError:
                return raw_output

        except asyncio.TimeoutError:
            for p in [sys_file_path, user_file_path]:
                if p:
                    Path(p).unlink(missing_ok=True)
            if attempt < max_retries:
                log.warning("Claude CLI timed out, retrying...")
                continue
            raise RuntimeError("Claude CLI timed out after all retries")

    raise RuntimeError("Claude CLI call failed after all retries")


def load_prompt(name: str) -> str:
    """Load a system prompt from the prompts/ directory."""
    prompt_path = Path(__file__).parent.parent / "prompts" / f"{name}.md"
    return prompt_path.read_text(encoding="utf-8")
