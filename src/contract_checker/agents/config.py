"""Agent settings, read from the environment (.env)."""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


def _env(name: str, default: str):
    return field(default_factory=lambda: os.getenv(name) or default)


@dataclass(frozen=True)
class Settings:
    provider: str = _env("MODEL_PROVIDER", "gemini")  # gemini | anthropic | ollama
    gemini_model: str = _env("GEMINI_MODEL", "")
    anthropic_model: str = _env("ANTHROPIC_MODEL", "claude-opus-5-6")
    ollama_model: str = _env("OLLAMA_MODEL", "")
    effort: str = _env("MODEL_EFFORT", "medium")
    max_steps: int = 80  # model calls plus tool rounds, per agent
    max_spawns: int = 3  # helper agents per run

    @property
    def model_name(self) -> str:
        return {"gemini": self.gemini_model, "anthropic": self.anthropic_model,
                "ollama": self.ollama_model}.get(self.provider, "")


def load_settings() -> Settings:
    load_dotenv()
    return Settings()
