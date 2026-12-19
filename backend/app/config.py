"""
App settings.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "SayDraw backend"
    app_version: str = "0.1.0"

    # ---------- LLM, through OpenRouter (see .env.example) ----------
    openrouter_api_key: str | None = None
    llm_chat_model: str = ""             # fast + cheap: the interview (asks what to draw)
    llm_draw_model: str = ""             # stronger reasoning: writes the SVG ("" = use the chat model)
    llm_structured_output: bool = True   # set False if your models don't support response_format json_schema
    llm_max_tokens: int = 16000
    max_svg_attempts: int = 3            # tries per drawing before giving up on a broken SVG

    # ---------- robot ----------
    pen_fixed: bool = False              # the pen can't lift (no servo): every drawing becomes ONE line


settings = Settings()
