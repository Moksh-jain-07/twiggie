from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    enforce_hours: bool = True

    class Config:
        env_file = ".env"


settings = Settings()
DATABASE_URL = settings.database_url
ENFORCE_HOURS = settings.enforce_hours
