from dataclasses import dataclass
import os

@dataclass(frozen=True)
class Settings:
    app_name: str = "Agentic Software Engineering Factory"
    environment: str = os.getenv("APP_ENV", "development")
    debug: bool = os.getenv("DEBUG", "true").lower() == "true"

settings = Settings()