"""Shared utilities: config loading, logging, retry logic, file helpers."""

from __future__ import annotations

import json
import logging
import os
import time
from functools import wraps
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.logging import RichHandler

console = Console()

LOG_FORMAT = "%(message)s"


def setup_logging(level: str = "INFO") -> logging.Logger:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=LOG_FORMAT,
        datefmt="[%X]",
        handlers=[RichHandler(console=console, rich_tracebacks=True)],
    )
    return logging.getLogger("lofi-pipeline")


logger = setup_logging()


def load_config(path: str | Path = "config.yaml") -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    raw = path.read_text()

    # Substitute ${ENV_VAR} patterns with actual env values
    for key, value in os.environ.items():
        raw = raw.replace(f"${{{key}}}", value)

    return yaml.safe_load(raw)


def load_manifest(config: dict[str, Any]) -> dict[str, Any]:
    manifest_path = Path(config["output"]["manifest_file"])
    if manifest_path.exists():
        return json.loads(manifest_path.read_text())
    return {"songs": [], "blocks": [], "uploads": []}


def save_manifest(config: dict[str, Any], manifest: dict[str, Any]) -> None:
    manifest_path = Path(config["output"]["manifest_file"])
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2))


def ensure_dirs(config: dict[str, Any]) -> None:
    for key in ("audio_dir", "images_dir", "videos_dir"):
        Path(config["output"][key]).mkdir(parents=True, exist_ok=True)


class InsufficientCreditsError(RuntimeError):
    """Raised when an API reports zero / insufficient credits (not retryable)."""


def retry(
    max_attempts: int = 3,
    delay: float = 2.0,
    backoff: float = 2.0,
    skip_exceptions: tuple[type[Exception], ...] = (),
):
    """Decorator for retrying a function with exponential backoff."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exc = None
            wait = delay
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    if skip_exceptions and isinstance(exc, skip_exceptions):
                        raise
                    last_exc = exc
                    if attempt < max_attempts:
                        logger.warning(
                            "Attempt %d/%d failed for %s: %s — retrying in %.1fs",
                            attempt,
                            max_attempts,
                            func.__name__,
                            exc,
                            wait,
                        )
                        time.sleep(wait)
                        wait *= backoff
            raise last_exc  # type: ignore[misc]

        return wrapper

    return decorator


def format_duration(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"
