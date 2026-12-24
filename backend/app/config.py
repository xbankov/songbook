from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://songbook:changeme@localhost:5432/songbook"
    # Production refuses the default key and password; see the validator below.
    secret_key: str = "changeme-secret-key-rotate-in-production"  # noqa: S105  as above
    cors_origins: str = "http://localhost:8081,http://localhost:5173"
    redis_url: str = "redis://localhost:6379/0"
    access_token_expire_minutes: int = 1440
    auth_username: str = "admin"
    auth_password: str = "admin"  # noqa: S105  as above
    environment: str = "development"
    backup_dir: str = "/backups"
    backup_retention_days: int = 7
    database_url_sync: str = "postgresql://songbook:changeme@localhost:5432/songbook"
    upload_dir: str = "/uploads"
    # Set at image build time from the release tag (or commit), so the running
    # app reports what was deployed. "dev" marks a build without one.
    app_version: str = "dev"

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    @field_validator("app_version")
    @classmethod
    def _validate_app_version(cls, value: str) -> str:
        value = value.strip()
        if not value:
            msg = "APP_VERSION must not be empty; leave it unset for dev"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        if self.environment.lower() != "production":
            return self
        insecure_keys = {
            "",
            "changeme",
            "changeme-secret-key",
            "changeme-secret-key-rotate-in-production",
            "dev-secret-key-not-for-production",
        }
        if self.secret_key in insecure_keys:
            msg = "SECRET_KEY must be set to a non-default value in production"
            raise ValueError(msg)
        if self.auth_password in {"", "admin", "changeme", "password"}:
            msg = "AUTH_PASSWORD must be set to a non-default value in production"
            raise ValueError(msg)
        return self


settings = Settings()
