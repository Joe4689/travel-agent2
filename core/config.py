from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(
        default="Travel Agent",
        validation_alias="APP_NAME"
    )

    app_version: str = Field(
        default="0.1.0",
        validation_alias="APP_VERSION"
    )

    ollama_base_url: str = Field(
        default="http://localhost:11434",
        validation_alias="OLLAMA_BASE_URL"
    )

    ollama_model: str = Field(
        default="qwen3:4b-thinking-2507-q4_K_M",
        validation_alias="OLLAMA_MODEL"
    )

    ollama_timeout: float = Field(
        default=60.0,
        gt=0,
        validation_alias="OLLAMA_TIMEOUT"
    )

    ollama_temperature: float = Field(
        default=0.0,
        ge=0,
        validation_alias="OLLAMA_TEMPERATURE"
    )

    ollama_seed: int = Field(
        default=42,
        validation_alias="OLLAMA_SEED"
    )

    ollama_num_ctx: int = Field(
        default=8192,
        gt=0,
        validation_alias="OLLAMA_NUM_CTX"
    )

    database_url: str | None = Field(
        default=None,
        validation_alias="DATABASE_URL"
    )

    # chats unused for this long are deleted
    chat_ttl_days: int = Field(
        default=30,
        gt=0,
        validation_alias="CHAT_TTL_DAYS"
    )

    liteapi_key: str | None = Field(
        default=None,
        validation_alias="LITEAPI_KEY"
    )

    geoapify_api_key: str | None = Field(
        default=None,
        validation_alias="GEOAPIFY_API_KEY"
    )

    geoapify_timeout: float = Field(
        default=20.0,
        gt=0,
        validation_alias="GEOAPIFY_TIMEOUT"
    )

    mlflow_tracking_uri: str = Field(
        # MLflow 3 refuses a plain ./mlruns folder
        default="sqlite:///mlflow.db",
        validation_alias="MLFLOW_TRACKING_URI"
    )

    # when set, every endpoint except /health needs it in the X-API-Key header
    api_access_key: str | None = Field(
        default=None,
        validation_alias="API_ACCESS_KEY"
    )

    chat_limit_per_minute: int = Field(
        default=20,
        gt=0,
        validation_alias="CHAT_LIMIT_PER_MINUTE"
    )

    plan_limit_per_minute: int = Field(
        default=5,
        gt=0,
        validation_alias="PLAN_LIMIT_PER_MINUTE"
    )

    plan_limit_per_day: int = Field(
        default=10,
        gt=0,
        validation_alias="PLAN_LIMIT_PER_DAY"
    )

    booking_limit_per_minute: int = Field(
        default=10,
        gt=0,
        validation_alias="BOOKING_LIMIT_PER_MINUTE"
    )

    # sign-ups and logins together, which also slows down guessing passwords
    auth_limit_per_minute: int = Field(
        default=10,
        gt=0,
        validation_alias="AUTH_LIMIT_PER_MINUTE"
    )

    # after this long, travellers log in again
    login_days: int = Field(
        default=30,
        gt=0,
        validation_alias="LOGIN_DAYS"
    )

    cookie_secure: bool = Field(
        default=False,
        validation_alias="COOKIE_SECURE"
    )

    enable_test_endpoints: bool = Field(
        default=False,
        validation_alias="ENABLE_TEST_ENDPOINTS"
    )

    # numbers for Prometheus on a port of their own; off when not set
    metrics_port: int | None = Field(
        default=None,
        validation_alias="METRICS_PORT"
    )

    metrics_host: str = Field(
        default="127.0.0.1",
        validation_alias="METRICS_HOST"
    )

    log_level: str = Field(
        default="INFO",
        validation_alias="LOG_LEVEL"
    )

    # AI hotel reranking configuration
    enable_hotel_reranker: bool = Field(
        default=True,
        validation_alias="ENABLE_HOTEL_RERANKER"
    )

    hotel_reranker_timeout: float = Field(
        default=30.0,
        gt=0,
        validation_alias="HOTEL_RERANKER_TIMEOUT"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
