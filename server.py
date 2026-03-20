"""
Tiny HTTP server for the Dev Agent dashboard.
Serves dashboard.html and exposes API endpoints for task data.

Usage:
    python server.py          # Start on port 8000
    python server.py --port 9000
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

# Ensure we can import from the dev-agent directory regardless of cwd
_AGENT_DIR = Path(__file__).resolve().parent
os.chdir(str(_AGENT_DIR))
sys.path.insert(0, str(_AGENT_DIR))
from config import config

AGENT_DIR = Path(__file__).parent
DATA_DIR = AGENT_DIR / "data"
LOG_DIR = config.log_dir
PROJECTS_DIR = config.projects_dir


class DashboardHandler(SimpleHTTPRequestHandler):

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/" or path == "/dashboard":
            self._serve_file(AGENT_DIR / "dashboard.html", "text/html")
        elif path == "/api/tasks":
            self._api_tasks()
        elif path == "/api/logs":
            self._api_logs()
        elif path == "/api/files":
            project = qs.get("project", [None])[0]
            self._api_files(project)
        elif path == "/api/meta":
            project = qs.get("project", [None])[0]
            self._api_meta(project)
        else:
            self.send_error(404)

    def _json_response(self, data: dict):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, path: Path, content_type: str):
        if not path.exists():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api_tasks(self):
        """Return all tasks from task_log.jsonl, enriched with meta data."""
        log_file = DATA_DIR / "task_log.jsonl"
        tasks = []
        if log_file.exists():
            for line in log_file.read_text(encoding="utf-8").strip().splitlines():
                try:
                    task = json.loads(line)
                    # Enrich with meta data if project_dir exists
                    if task.get("project_dir"):
                        project = Path(task["project_dir"])
                        if not project.is_absolute():
                            project = _AGENT_DIR / project
                        meta_path = project / ".agent-meta.json"
                        if meta_path.exists():
                            try:
                                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                                task["description"] = meta.get("plan", {}).get("description", "")
                                task["language"] = meta.get("plan", {}).get("language", "")
                                task["framework"] = meta.get("plan", {}).get("framework")
                                task["mode"] = meta.get("mode", "create")
                                task["test_command"] = meta.get("plan", {}).get("test_command", "")
                                task["folder_name"] = project.name
                            except json.JSONDecodeError:
                                pass
                    tasks.append(task)
                except json.JSONDecodeError:
                    continue
        self._json_response({
            "tasks": tasks,
            "inbox_dir": str(config.inbox_dir),
            "projects_dir": str(PROJECTS_DIR),
        })

    def _api_logs(self):
        """Return recent log lines from the latest log file."""
        lines = []
        if LOG_DIR.exists():
            log_files = sorted(LOG_DIR.glob("*.jsonl"), reverse=True)
            if log_files:
                raw_lines = log_files[0].read_text(encoding="utf-8").strip().splitlines()
                # Parse JSON log entries into readable format
                for raw in raw_lines[-100:]:  # last 100 lines
                    try:
                        entry = json.loads(raw)
                        ts = entry.get("timestamp", "")[:19].replace("T", " ")
                        level = entry.get("level", "INFO")
                        msg = entry.get("message", raw)
                        lines.append(f"[{ts}] {level:8s} {msg}")
                    except json.JSONDecodeError:
                        lines.append(raw)
        self._json_response({"lines": lines})

    def _api_files(self, project_dir: str | None):
        """Return file listing for a project directory."""
        if not project_dir:
            self._json_response({"files": []})
            return

        project = Path(project_dir)
        if not project.is_absolute():
            project = AGENT_DIR / project

        if not project.exists():
            self._json_response({"files": []})
            return

        files = []
        skip_dirs = {"__pycache__", "node_modules", ".git", "venv", ".venv", ".pytest_cache"}
        skip_exts = {".pyc", ".pyo", ".exe", ".dll", ".so", ".dylib"}

        for p in sorted(project.rglob("*")):
            if p.is_dir():
                continue
            if any(part in skip_dirs for part in p.parts):
                continue
            if p.suffix in skip_exts:
                continue
            if p.name == ".agent-meta.json":
                continue

            rel = p.relative_to(project).as_posix()
            size = p.stat().st_size
            size_str = f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"

            content = ""
            try:
                content = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, PermissionError):
                content = "[binary file]"

            files.append({
                "path": rel,
                "size": size_str,
                "content": content[:10000],  # cap at 10KB
            })

        self._json_response({"files": files})

    def _api_meta(self, project_dir: str | None):
        """Return .agent-meta.json for a project."""
        if not project_dir:
            self._json_response({})
            return

        project = Path(project_dir)
        if not project.is_absolute():
            project = AGENT_DIR / project

        meta_path = project / ".agent-meta.json"
        if meta_path.exists():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                self._json_response(data)
                return
            except json.JSONDecodeError:
                pass
        self._json_response({})

    def log_message(self, format, *args):
        # Suppress default request logging to keep terminal clean
        pass


def main():
    parser = argparse.ArgumentParser(description="Dev Agent Dashboard Server")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    server = HTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"Dashboard running at http://localhost:{args.port}")
    print(f"  Tasks data: {DATA_DIR / 'task_log.jsonl'}")
    print(f"  Logs: {LOG_DIR}")
    print(f"  Projects: {PROJECTS_DIR}")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
