from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql://rightshelf:rightshelf@localhost:5432/rightshelf"
    data_dir: Path = Path("../data")
    models_dir: Path = Path("../models")

    # First admin, created on start-up when there are no users yet.
    admin_email: str = ""
    admin_password: str = ""

    cookie_secure: bool = False
    session_days: int = 14
    max_upload_mb: int = 100
    max_pages: int = 300
    max_pixels: int = 80_000_000
    ocr_languages: str = "eng"
    transcribe: bool = True  # turn speech in video and audio into text
    whisper_model: str = "base"  # tiny, base, small or medium: slower and more accurate in that order
    run_worker: bool = True

    # Who writes the answers: "offline" (quotes the best passages), "anthropic" or "openai" (any compatible API).
    answer_engine: str = "offline"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-6"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = ""
    # Send images to the answer engine to be described when they are uploaded.
    describe_images: bool = True


settings = Settings()
