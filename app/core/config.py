from dataclasses import dataclass
import os
from pathlib import Path


def load_env_file(env_path: str | Path | None = None) -> dict[str, str]:
    """Load key=value pairs from a .env file into os.environ (setdefault)."""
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
    environment: str = os.getenv("APP_ENV", "development")
    debug: bool = os.getenv("DEBUG", "true").lower() == "true"


settings = Settings()