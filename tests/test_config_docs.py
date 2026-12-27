from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_env_example_lists_configuration_variables():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in (
        "DATABASE_URL",
        "ENFORCE_HOURS",
        "ORDER_INTERVAL",
        "ALLOWED_HOSTS",
        "MCP_URL",
        "EVAL_TOKEN_RATE_LIMIT",
        "EVAL_TOKEN_RATE_WINDOW",
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_MODEL",
        "GEMINI_MODEL",
    ):
        assert f"{key}=" in text, key


def test_readme_eval_token_uses_post_with_json_body():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "POST http://127.0.0.1:8000/api/eval/token" in text
    assert "Content-Type: application/json" in text
