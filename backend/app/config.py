"""
App settings.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "SayDraw backend"
    app_version: str = "0.1.0"

    # ---------- LLM (chat -> SVG), through OpenRouter ----------
    # put these in backend/.env:  OPENROUTER_API_KEY=...   LLM_MODEL=<model id from openrouter.ai/models>
    openrouter_api_key: str | None = None
    llm_model: str = ""
    llm_structured_output: bool = True   # set False if your model doesn't support response_format json_schema
    llm_max_tokens: int = 8000
    max_svg_attempts: int = 3            # LLM tries per message before giving up on a broken SVG


settings = Settings()
