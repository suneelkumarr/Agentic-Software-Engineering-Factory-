from dataclasses import dataclass
import os
from pathlib import Path


def load_env_file(env_path: str | Path | None = None) -> dict[str, str]:
    """Load simple KEY=VALUE entries from a .env file into os.environ.

    Uses ``os.environ.setdefault`` so explicit process environment variables
    always take precedence.

    Supported format (intentionally minimal, no external dependencies):
    - Blank lines and lines starting with ``#`` are ignored.
    - Single-line ``KEY=VALUE`` pairs (optional surrounding ``'`` or ``"``).
    - Inline ``#`` comments, escaped quotes, and multiline values are not
      supported.
    """
    target = (
        Path(env_path)
        if env_path is not None
        else Path(__file__).resolve().parents[2] / ".env"
    )
    if not target.is_file():
        return {}

    loaded: dict[str, str] = {}
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        os.environ.setdefault(key, value)
        loaded[key] = value
    return loaded


@dataclass(frozen=True)
class Settings:
    app_name: str = "Agentic Software Engineering Factory"
    environment: str = "development"
    debug: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            environment=os.getenv("APP_ENV", "development"),
            debug=os.getenv("DEBUG", "true").lower() == "true",
        )


def get_settings(
    load_env: bool = False,
    env_path: str | Path | None = None,
) -> Settings:
    """Build Settings from the environment, optionally loading .env first."""
    if load_env:
        load_env_file(env_path)
    return Settings.from_env()


settings = Settings.from_env()
