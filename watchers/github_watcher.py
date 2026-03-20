from __future__ import annotations

import asyncio
import json
from pathlib import Path

from config import config
from logger import log
from task_queue import Task, TaskSource

SEEN_FILE = Path(__file__).parent.parent / "data" / "seen_issues.json"


class GitHubWatcher:
    """Polls configured GitHub repos for issues with the agent-task label."""

    def __init__(self, queue: asyncio.Queue):
        self._queue = queue
        self._seen = _load_seen()

    async def start(self) -> None:
        if not config.github_token or not config.github_repos:
            log.info("GitHub watcher disabled (no token or repos configured)")
            return

        from github import Github

        gh = Github(config.github_token)
        log.info(f"GitHub watcher started for repos: {config.github_repos}")

        try:
            while True:
                for repo_name in config.github_repos:
                    try:
                        await self._poll_repo(gh, repo_name)
                    except Exception as e:
                        log.error(f"Error polling {repo_name}: {e}")
                await asyncio.sleep(config.github_poll_interval)
        except asyncio.CancelledError:
            log.info("GitHub watcher stopped")

    async def _poll_repo(self, gh, repo_name: str) -> None:
        # Run blocking GitHub API call in executor
        loop = asyncio.get_running_loop()
        repo = await loop.run_in_executor(None, gh.get_repo, repo_name)
        issues = await loop.run_in_executor(
            None,
            lambda: list(repo.get_issues(
                state="open",
                labels=[config.github_issue_label],
            ))
        )

        for issue in issues:
            issue_key = f"{repo_name}#{issue.number}"
            if issue_key in self._seen:
                continue

            # Build task from issue
            text_parts = [f"# {issue.title}\n"]
            if issue.body:
                text_parts.append(issue.body)

            task = Task(
                source=TaskSource.GITHUB,
                source_text="\n\n".join(text_parts),
                metadata={
                    "repo": repo_name,
                    "issue_number": issue.number,
                    "issue_url": issue.html_url,
                    "source_name": f"github-{repo_name}-{issue.number}",
                },
            )

            log.info(f"New GitHub issue: {issue_key} '{issue.title}' -> task {task.id}")
            self._queue.put_nowait(task)

            self._seen.add(issue_key)
            _save_seen(self._seen)


def _load_seen() -> set[str]:
    if SEEN_FILE.exists():
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        return set(data)
    return set()


def _save_seen(seen: set[str]) -> None:
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(json.dumps(sorted(seen)), encoding="utf-8")
