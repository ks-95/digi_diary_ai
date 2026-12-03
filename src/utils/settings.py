from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(
            str(BASE_DIR / ".env"),
            str(BASE_DIR.parent / ".env"),
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Deployment Mode:
    # - STATION_OFFLINE: Air-gapped / local SQLite or Postgres + local Ollama + deterministic rule engine
    # - DEMO_CLOUD: Render + Supabase + optional Ollama / instant deterministic rule engine (zero 3rd-party cloud AI)
    DEPLOYMENT_MODE: str = "STATION_OFFLINE"
    APP_VERSION: str = "2.0.0"
    RULE_PACK_VERSION: str = "wbp-bnss-2026.1"
    DEFAULT_LEGAL_CODE: str = "BNSS_2023"

    DB_CONNECTION: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/digital_diary"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: float = 30.0
    DB_SSL: bool = False
    ENVIRONMENT: str = "development"
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5000,http://localhost:5173,http://localhost:8000"
    STORAGE_BACKEND: str = "local"
    EVIDENCE_STORAGE_DIR: str = "storage/evidence"
    SUPABASE_URL: str = ""
    SUPABASE_SECRET_KEY: str = ""
    # Legacy key name retained for existing deployments during key migration.
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "case-files"

    # Local / Self-Hosted AI (Ollama + Deterministic Rule Engine)
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.1:8b"
    OLLAMA_VISION_MODEL: str = "minicpm-v:latest"
    OLLAMA_KEEP_ALIVE: str = "30m"
    OLLAMA_TIMEOUT_SECONDS: float = 45.0

    # Auth & Offline Station Licensing
    JWT_SECRET_KEY: str = ""
    LICENSE_SIGNING_SECRET: str = ""
    ADMIN_API_KEY: str = ""
    TELEMETRY_ENABLED: bool = True

    # Razorpay (DEMO_CLOUD / online SaaS) & Offline Licensing
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    RAZORPAY_PLAN_ID: str = ""
    RAZORPAY_TOTAL_COUNT: int = 120
    BILLING_ENFORCED: bool = False
    AUTO_INIT_DB: bool = True
    RUN_MIGRATIONS_ON_STARTUP: bool = False


settings = Settings()
