"""Build the chat model. This is the only file that knows about providers."""
from contract_checker.agents.config import Settings


def build_model(settings: Settings):
    if settings.provider == "gemini":
        if not settings.gemini_model:
            raise ValueError("set GEMINI_MODEL in .env")
        from langchain_google_genai import ChatGoogleGenerativeAI  # reads GOOGLE_API_KEY
        return ChatGoogleGenerativeAI(model=settings.gemini_model, max_tokens=16000, retries=4,
                                      request_timeout=600)
    if settings.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=settings.anthropic_model, max_tokens=16000, max_retries=4, default_request_timeout=600,
            output_config={"effort": settings.effort},
            betas=["server-side-fallback-2026-07-01"],  # retry a refused request on another model
            model_kwargs={"fallbacks": "default", "cache_control": {"type": "ephemeral"}})
    if settings.provider == "ollama":
        if not settings.ollama_model:
            raise ValueError("set OLLAMA_MODEL in .env")
        from langchain_ollama import ChatOllama
        return ChatOllama(model=settings.ollama_model)
    raise ValueError(f"unknown MODEL_PROVIDER: {settings.provider!r}")
