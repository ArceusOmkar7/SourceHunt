from typing import TypeVar

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

from .config import settings

T = TypeVar("T", bound=BaseModel)


def use_openai() -> bool:
    return settings.llm_provider.lower() == "openai"


def model_name() -> str:
    return settings.openai_model if use_openai() else settings.ollama_model


def get_llm(temperature: float = 0.0) -> BaseChatModel:
    if use_openai():
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.openai_model,
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key or "none",
            temperature=temperature,
            timeout=settings.openai_timeout,
            max_retries=2,
        )
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=settings.ollama_model,
        base_url=settings.ollama_base_url,
        temperature=temperature,
        num_ctx=settings.ollama_num_ctx,
        reasoning=settings.ollama_reasoning,
    )


def structured(schema: type[T], system: str, user: str) -> T | None:
    """One structured-output call; retries once, returns None if the model can't comply."""
    # Tool calling is the form OpenAI-compatible proxies support most widely (json_schema often is not).
    llm = (get_llm().with_structured_output(schema, method="function_calling") if use_openai()
           else get_llm().with_structured_output(schema))
    for _ in range(2):
        try:
            out = llm.invoke([("system", system), ("user", user)])
        except Exception:
            continue
        if out is not None:
            return out
    return None


def llm_status() -> dict:
    """Is the configured model reachable and available? Short timeout: this backs /health."""
    if use_openai():
        import httpx

        try:
            r = httpx.get(settings.openai_base_url.rstrip("/") + "/models", timeout=3,
                          headers={"Authorization": f"Bearer {settings.openai_api_key}"})
            ids = [m.get("id") for m in r.json().get("data", [])] if r.status_code == 200 else []
            return {"reachable": r.status_code == 200, "installed": settings.openai_model in ids}
        except Exception:
            return {"reachable": False, "installed": False}
    try:
        import ollama

        names = [getattr(m, "model", "") for m in
                 ollama.Client(host=settings.ollama_base_url, timeout=3).list().models]
        return {"reachable": True, "installed": any(n == settings.ollama_model or
                                                    n.startswith(settings.ollama_model + ":") for n in names)}
    except Exception:
        return {"reachable": False, "installed": False}
