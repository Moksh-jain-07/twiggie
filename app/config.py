from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    enforce_hours: bool = True
    order_interval: int = 5

    class Config:
        env_file = ".env"


settings = Settings()
DATABASE_URL = settings.database_url
ENFORCE_HOURS = settings.enforce_hours
ORDER_INTERVAL = settings.order_interval
