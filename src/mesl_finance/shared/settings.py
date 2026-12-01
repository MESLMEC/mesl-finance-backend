from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings (prefix MESL_). Secrets never have defaults."""

    model_config = SettingsConfigDict(env_prefix="MESL_", env_file=".env", extra="ignore")

    database_url: str  # postgresql+asyncpg://labapp:...@host:5432/dbname  (the limited app role)
    admin_database_url: SecretStr  # owner/superuser DSN; migrations, bootstrap and tests only
    oidc_issuer: str
    oidc_audience: str
    oidc_roles_claim: str
    oidc_org_id: str
    timezone: str = "Asia/Dhaka"
    cors_origins: list[str] = []  # MESL_CORS_ORIGINS: JSON list; allowed browser origins
