"""Provider-agnostic access to an LLM with structured output and retries.

Switch provider in .env:  LLM_PROVIDER=mock | openai | anthropic
"""
from __future__ import annotations

import time

from pydantic import BaseModel

from src import config
from src.mock_llm import MockLLM


def get_llm():
    p = config.provider()
    if p == "mock":
        return MockLLM()
    if p == "openai":
        from langchain_openai import ChatOpenAI
        if not config.model_name():
            raise RuntimeError("Set OPENAI_MODEL in your .env file to a current OpenAI model name.")
        return ChatOpenAI(model=config.model_name())
    if p == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=config.model_name())
    raise ValueError(f"Unknown LLM_PROVIDER '{p}'. Use mock, openai or anthropic.")


def structured_call(schema: type[BaseModel], system: str, user: str,
                    retries: int = config.LLM_RETRIES) -> tuple[BaseModel, int]:
    """Ask the LLM for an answer matching `schema`. Returns (result, retries_used).

    Failed calls and invalid responses are retried with a short backoff.
    """
    llm = get_llm()
    kwargs = {"method": "function_calling"} if config.provider() == "openai" else {}
    runnable = llm.with_structured_output(schema, **kwargs)
    last_error = None
    for attempt in range(retries + 1):
        try:
            result = runnable.invoke([("system", system), ("human", user)])
            if isinstance(result, dict):
                result = schema(**result)
            if not isinstance(result, schema):
                raise ValueError(f"Expected {schema.__name__}, got {type(result).__name__}")
            return result, attempt
        except Exception as exc:  # network errors, rate limits, invalid output
            last_error = exc
            if config.provider() != "mock" and attempt < retries:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"LLM call failed after {retries + 1} attempts: {last_error}")
