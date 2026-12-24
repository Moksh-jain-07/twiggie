from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    enforce_hours: bool = True
    order_interval: int = 5
    allowed_hosts: str = "localhost,127.0.0.1"

    class Config:
        env_file = ".env"


settings = Settings()
DATABASE_URL = settings.database_url
ENFORCE_HOURS = settings.enforce_hours
ORDER_INTERVAL = settings.order_interval
ALLOWED_HOSTS = [h.strip() for h in settings.allowed_hosts.split(",") if h.strip()]
