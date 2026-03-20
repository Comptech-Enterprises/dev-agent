from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings


class AgentConfig(BaseSettings):
    model_config = {"env_file": ".env", "env_prefix": "AGENT_"}

    # Claude Code CLI
    claude_cli: str = "claude"
    claude_model: str = "sonnet"

    # GitHub
    github_token: str = ""
    github_repos: list[str] = []
    github_poll_interval: int = 60
    github_issue_label: str = "agent-task"

    # Paths
    inbox_dir: Path = Path.home() / "Desktop" / "agent-inbox"
    projects_dir: Path = Path.home() / "Desktop" / "agent-projects"

    # Execution
    max_retries: int = 5
    test_timeout: int = 120

    # Logging
    log_level: str = "INFO"
    log_dir: Path = Path.home() / "Desktop" / "dev-agent" / "logs"


config = AgentConfig()
