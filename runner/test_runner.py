from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from config import config
from logger import log


@dataclass
class TestResult:
    passed: bool
    output: str
    return_code: int


async def run_tests(project_dir: Path, test_command: str) -> TestResult:
    """Run the test command in the project directory and capture output."""
    log.info(f"Running tests: {test_command} (in {project_dir})")

    try:
        proc = await asyncio.create_subprocess_shell(
            test_command,
            cwd=str(project_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        try:
            stdout, _ = await asyncio.wait_for(
                proc.communicate(),
                timeout=config.test_timeout,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            output = f"Test command timed out after {config.test_timeout}s"
            log.warning(output)
            return TestResult(passed=False, output=output, return_code=-1)

        output = stdout.decode("utf-8", errors="replace")
        passed = proc.returncode == 0

        if passed:
            log.info("Tests PASSED")
        else:
            log.warning(f"Tests FAILED (exit code {proc.returncode})")
            # Log first 500 chars of output for quick debugging
            preview = output[:500] if len(output) > 500 else output
            log.warning(f"Test output preview:\n{preview}")

        return TestResult(passed=passed, output=output, return_code=proc.returncode)

    except Exception as e:
        error_msg = f"Failed to run test command: {e}"
        log.error(error_msg)
        return TestResult(passed=False, output=error_msg, return_code=-1)


async def run_setup(project_dir: Path, setup_commands: list[str]) -> bool:
    """Run setup commands (e.g., install dependencies). Returns True if all succeed."""
    for cmd in setup_commands:
        log.info(f"Running setup: {cmd}")
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                cwd=str(project_dir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
            output = stdout.decode("utf-8", errors="replace")

            if proc.returncode != 0:
                log.error(f"Setup command failed: {cmd}\n{output}")
                return False
            log.info(f"Setup succeeded: {cmd}")
        except asyncio.TimeoutError:
            log.error(f"Setup command timed out: {cmd}")
            return False
        except Exception as e:
            log.error(f"Setup command error: {cmd} -> {e}")
            return False

    return True
