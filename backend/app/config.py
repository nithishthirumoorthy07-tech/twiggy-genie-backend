from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    app_name: str = "Twiggy Genie API"
    app_version: str = "1.0.0"
    log_level: str = "INFO"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    # Database
    database_url: str = "sqlite:///./twiggy_genie.db"

    # Security / JWT
    jwt_secret_key: str = "dev-insecure-secret-change-in-production-twiggy-genie-2026"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 1440

    # Gemini AI
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # MCP Server
    twiggy_api_base_url: str = "http://127.0.0.1:8000"
    mcp_mount_path: str = "/mcp"

    # Business rules / guardrails
    confirmation_ttl_minutes: int = 10
    order_simulator_enabled: bool = True
    order_simulator_interval_seconds: int = 15
    high_value_budget_threshold_inr: float = 2000.0
    delivery_fee_base_inr: float = 25.0
    delivery_fee_per_km_inr: float = 6.0
    packaging_fee_inr: float = 15.0
    tax_rate: float = 0.05  # 5% GST
    free_delivery_subtotal_inr: float = 499.0

    # Dataset overrides
    dataset_restaurants_path: str = ""
    dataset_dishes_path: str = ""
    dataset_intents_path: str = ""

    @property
    def cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def normalized_database_url(self) -> str:
        """Normalize postgres:// URLs from Render/Heroku to postgresql+psycopg://."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url and "+asyncpg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
