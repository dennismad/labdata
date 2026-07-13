"""Application settings loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_prefix="labdata_",
    )

    database_url: str = Field(
        default="postgresql+psycopg://labdata:labdata@localhost:5433/labdata",
        description="SQLAlchemy database URL",
    )

    storage_root: Path = Field(
        default=Path("/var/lib/labdata/files"),
        description="Directory where raw data files are stored",
    )

    configs_dir: Path = Field(
        default=Path("./configs"),
        description="Directory containing parser and ontology configs",
    )

    web_host: str = "0.0.0.0"
    web_port: int = 8000
    web_api_key: SecretStr | None = Field(
        default=None,
        description="Shared API key required by the web application",
    )
    allow_anonymous: bool = Field(
        default=False,
        description="Explicitly allow unauthenticated web access (development only)",
    )
    upload_max_bytes: int = Field(
        default=10 * 1024 * 1024 * 1024,
        gt=0,
        description="Maximum size of one browser-uploaded raw file",
    )
    upload_max_files: int = Field(
        default=100,
        gt=0,
        le=1000,
        description="Maximum number of files in one browser upload batch",
    )

    log_level: str = "INFO"

    @property
    def parsers_dir(self) -> Path:
        return self.configs_dir / "parsers"

    @property
    def ontologies_dir(self) -> Path:
        return self.configs_dir / "ontologies"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
