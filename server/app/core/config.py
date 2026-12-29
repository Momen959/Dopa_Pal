import os
import secrets
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    PROJECT_NAME: str = "dopaPal"
    API_V1_STR: str = "/api/v1"
    
    # Database and Cache configuration
    # Default to SQLite for local dev; override with env var for PostgreSQL in Docker
    DATABASE_URL: str = "sqlite:///./dopapal_dev.db"
    REDIS_URL: str = "redis://redis:6379/0"
    
    # Security Configuration (never ship a static secret; override via SECRET_KEY env var in production)
    SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    BACKUP_AUTOMATED_ACTIVE: bool = False

    # Paid Cloud TTS + Disk Cache Configuration (Flow 7c Part 3 — no unofficial endpoints)
    # TTS_PROVIDER: "openai" | "azure" | "recorded" | "offline"
    TTS_PROVIDER: str = "openai"
    TTS_API_KEY: str = ""
    TTS_API_BASE_URL: str = "https://api.openai.com/v1"
    TTS_OPENAI_MODEL: str = "gpt-4o-mini-tts"
    TTS_AZURE_REGION: str = ""
    TTS_CACHE_DIR: str = "./.tts_cache"
    TTS_RECORDED_DIR: str = "./recorded_audio"
    
    # Google OAuth settings (External integration)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    # Notion OAuth settings (External integration)
    NOTION_CLIENT_ID: str = ""
    NOTION_CLIENT_SECRET: str = ""
    NOTION_OAUTH_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/notion/callback"

    # Jira OAuth settings (External integration)
    JIRA_CLIENT_ID: str = ""
    JIRA_CLIENT_SECRET: str = ""
    JIRA_OAUTH_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/jira/callback"

    # AI / NLP Module Configuration
    # LLM_PROVIDER: "ollama" (local), "api" (external API), "auto" (API with Ollama fallback), or "off"
    LLM_PROVIDER: str = "auto"
    AI_USE_LLM: bool = False  # Deterministic-first: LLM enrichment is opt-in

    # Generic OpenAI-compatible external API configuration (OpenAI, OpenRouter, Groq, Nvidia, etc.)
    LLM_API_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_API_MODEL: str = ""

    # Local Ollama configuration
    OLLAMA_BASE_URL: str = ""
    OLLAMA_API_KEY: str = "ollama"
    OLLAMA_MODEL: str = ""

    # Legacy / provider-specific aliases (kept for backwards compatibility)
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_API_KEY: str = ""
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    LLM_FALLBACK_BASE_URL: str = "http://host.docker.internal:11434/v1"
    LLM_FALLBACK_API_KEY: str = "ollama"
    LLM_FALLBACK_MODEL: str = "qwen2.5:0.5b-instruct"
    OPENAI_API_KEY: str = ""

    # Speech-to-Text (Multilingual Whisper / Fallback) Configuration
    STT_PROVIDER: str = "auto"  # "auto" | "openai" | "local" | "google"
    STT_API_BASE_URL: str = ""
    STT_API_KEY: str = ""
    WHISPER_MODEL: str = "whisper-1"

    # Optional Focus Orb USB Serial Bridge Auto-Attach (off by default)
    ORB_SERIAL_PORT: str = ""
    ORB_SERIAL_BAUD: int = 115200
    
    # Optional local file system path for configuration fallback
    model_config = SettingsConfigDict(
        env_file=[".env", "../.env"],
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
