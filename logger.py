from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from config import config


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "module": record.module,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)


def setup_logger(name: str = "dev-agent") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(config.log_level)

    if logger.handlers:
        return logger

    # Console handler — human-readable
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(
        logging.Formatter("[%(asctime)s] %(levelname)-8s %(message)s", datefmt="%H:%M:%S")
    )
    logger.addHandler(console)

    # File handler — JSON lines
    config.log_dir.mkdir(parents=True, exist_ok=True)
    log_file = config.log_dir / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.jsonl"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(JSONFormatter())
    logger.addHandler(file_handler)

    return logger


log = setup_logger()
