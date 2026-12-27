from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    enforce_hours: bool = True
    order_interval: int = 5
    allowed_hosts: str = "localhost,127.0.0.1"
    eval_token_rate_limit: int = 100
    eval_token_rate_window: int = 60
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    gemini_model: str | None = None

    class Config:
        env_file = ".env"


settings = Settings()
DATABASE_URL = settings.database_url
ENFORCE_HOURS = settings.enforce_hours
ORDER_INTERVAL = settings.order_interval
ALLOWED_HOSTS = [h.strip() for h in settings.allowed_hosts.split(",") if h.strip()]
EVAL_TOKEN_RATE_LIMIT = settings.eval_token_rate_limit
EVAL_TOKEN_RATE_WINDOW = settings.eval_token_rate_window
