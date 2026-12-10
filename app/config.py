from functools import lru_cache
from ipaddress import ip_network
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "EcoTrack"
    environment: str = "development"
    secret_key: SecretStr = Field(
        default=SecretStr("development-only-secret-key-change-me"),
        repr=False,
    )
    database_url: str = Field(min_length=1, repr=False)
    redis_url: SecretStr | None = Field(default=None, repr=False)
    test_database_url: str = "sqlite:///./test_ecotrack.sqlite3"
    session_cookie_name: str = "ecotrack_session"
    csrf_cookie_name: str = "ecotrack_csrf"
    session_ttl_hours: int = Field(default=24, gt=0)
    database_pool_size: int = Field(default=5, ge=1, le=10)
    database_max_overflow: int = Field(default=10, ge=0, le=10)
    database_pool_timeout_seconds: int = Field(default=30, ge=1, le=60)
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    trusted_proxy_cidrs: str = ""
    rate_limit_login_per_minute: int = Field(default=5, gt=0)
    rate_limit_chat_per_minute: int = Field(default=10, gt=0)
    ai_provider: Literal["mock", "openai_compatible"] = "mock"
    ai_api_key: str | None = Field(default=None, repr=False)
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = "gpt-4o-mini"

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "test", "production"}:
            raise ValueError("ENVIRONMENT must be development, test, or production")
        return normalized

    @field_validator("ai_api_key", mode="before")
    @classmethod
    def normalize_ai_api_key(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        return value

    @property
    def allowed_host_list(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def trusted_proxy_networks(self) -> list[str]:
        raw = self.trusted_proxy_cidrs.strip()
        if not raw:
            return []
        entries = raw.split(",")
        if any(not entry.strip() for entry in entries):
            raise ValueError("TRUSTED_PROXY_CIDRS must contain only IP addresses or CIDRs")
        networks = []
        for entry in entries:
            candidate = entry.strip()
            if candidate == "*":
                raise ValueError("TRUSTED_PROXY_CIDRS must not use a wildcard")
            try:
                network = ip_network(candidate, strict=False)
            except ValueError:
                raise ValueError(
                    "TRUSTED_PROXY_CIDRS must contain only valid IP addresses or CIDRs"
                ) from None
            if network.prefixlen == 0:
                raise ValueError("TRUSTED_PROXY_CIDRS must not trust an entire address family")
            networks.append(str(network))
        return networks

    @property
    def redis_connection_url(self) -> str | None:
        if self.redis_url is None:
            return None
        return self.redis_url.get_secret_value()

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        if self.ai_provider == "openai_compatible":
            if not self.ai_api_key:
                raise ValueError("AI_API_KEY is required for the OpenAI-compatible provider")
            if not self.ai_model.strip():
                raise ValueError("AI_MODEL must not be empty")
            parsed_ai_url = urlsplit(self.ai_base_url)
            is_local_http = (
                parsed_ai_url.scheme == "http"
                and parsed_ai_url.hostname in {"localhost", "127.0.0.1", "::1"}
            )
            if (
                not parsed_ai_url.hostname
                or parsed_ai_url.username
                or parsed_ai_url.password
                or (parsed_ai_url.scheme != "https" and not is_local_http)
            ):
                raise ValueError(
                    "AI_BASE_URL must use HTTPS except for localhost development endpoints"
                )
        if self.cookie_samesite.lower() not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE must be lax, strict, or none")
        if self.cookie_samesite.lower() == "none" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true when COOKIE_SAMESITE is none")
        # Validate proxy input in every environment, even when local development
        # deliberately leaves proxy headers untrusted.
        trusted_proxy_networks = self.trusted_proxy_networks
        if self.environment.lower() == "production":
            secret_key_value = self.secret_key.get_secret_value().lower()
            if any(
                marker in secret_key_value
                for marker in ("development-only", "replace-with", "change-me", "example")
            ):
                raise ValueError("SECRET_KEY must be configured for production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if not self.allowed_host_list or "*" in self.allowed_host_list:
                raise ValueError("ALLOWED_HOSTS must contain explicit production hosts")
            try:
                database_url = make_url(self.database_url)
            except (ArgumentError, ValueError):
                raise ValueError("Production DATABASE_URL is invalid") from None
            if (
                database_url.drivername != "postgresql+psycopg"
                or not database_url.host
            ):
                raise ValueError("Production DATABASE_URL must use PostgreSQL with psycopg")
            sslmode = database_url.query.get("sslmode")
            if sslmode not in {"require", "verify-ca", "verify-full"}:
                raise ValueError(
                    "Production DATABASE_URL must configure PostgreSQL TLS with sslmode"
                )
            if self.redis_url is None:
                raise ValueError("REDIS_URL is required in production")
            try:
                parsed_redis_url = urlsplit(self.redis_connection_url or "")
                redis_host = parsed_redis_url.hostname
                _ = parsed_redis_url.port
            except ValueError:
                raise ValueError(
                    "Production REDIS_URL must be a valid rediss:// TCP URL"
                ) from None
            if (
                parsed_redis_url.scheme != "rediss"
                or not redis_host
            ):
                raise ValueError(
                    "Production REDIS_URL must be a valid rediss:// TCP URL"
                )
            if not parsed_redis_url.username or not parsed_redis_url.password:
                raise ValueError(
                    "Production REDIS_URL must include an ACL username and password"
                )
            if not trusted_proxy_networks:
                raise ValueError(
                    "TRUSTED_PROXY_CIDRS must contain verified proxy IP addresses or CIDRs in production"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
