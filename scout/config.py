"""Configuration: loads secrets from process env or the project .env file.

Keys are never printed or logged. Only the names of present keys are exposed.
"""
import os
from pathlib import Path

ENV_FILES = [
    Path(__file__).resolve().parent.parent / ".env",
]

_loaded = False


def load_env():
    global _loaded
    if _loaded:
        return
    for path in ENV_FILES:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v and k not in os.environ:
                os.environ[k] = v
    _loaded = True


def get(name, default=None):
    load_env()
    return os.environ.get(name, default)


def key_status():
    """Reports presence only, never values."""
    load_env()
    return {
        "nebius": bool(os.environ.get("NEBIUS_API_KEY")),
        "tavily": bool(os.environ.get("TAVILY_API_KEY")),
    }
