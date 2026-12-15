import uuid

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "ticketing"
    environment: str = "local"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: SecretStr
    database_pool_size: int = 5
    database_echo: bool = False
    rabbitmq_url: SecretStr
    outbox_poll_seconds: float = Field(default=1.0, gt=0)
    reservation_ttl_minutes: int = Field(default=15, gt=0)
    payment_shop_id: str | None = None
    payment_secret_key: SecretStr | None = Field(default=None, repr=False)
    payment_return_url: str | None = None
    events_url: str = "http://events:8000"
    yookassa_test_shop_id: str = ""
    yookassa_test_secret_key: SecretStr = Field(default=SecretStr(""), repr=False)
    # Кеш ответов прав Events (tusumba-common); без адреса клиент прав ходит в Events без кеша.
    redis_url: SecretStr | None = None
    # Заглушка друзей до подключения Identity в Спринте 3: {"<user_id>": ["<friend_id>", ...]}.
    friends_stub: dict[uuid.UUID, list[uuid.UUID]] = Field(default_factory=dict)

    @field_validator("database_url")
    @classmethod
    def _require_asyncpg(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must start with postgresql+asyncpg://")
        return value
