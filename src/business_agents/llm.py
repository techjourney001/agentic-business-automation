"""One small interface over the language models: OpenAI, Claude, or offline rules that need no account."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from business_agents.config import MAX_AGENT_TURNS, MAX_OUTPUT_TOKENS, MODELS, PRICES
from business_agents.investigation import TOOLS, Toolbox
from business_agents.schemas import Investigation


class ModelError(RuntimeError):
    """The provider gave no usable answer. The person sees this message; the run stops safely."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        price_in, price_out = PRICES[self.model]
        return (self.input_tokens * price_in + self.output_tokens * price_out) / 1_000_000


class Meter(Protocol):
    """Stops a call that could pass the spending limit, and records what each call cost."""

    def check(self, characters: int) -> None: ...
    def add(self, usage: Usage) -> None: ...


class OpenAIModel:
    def __init__(self, model: str):
        import openai
        self.errors, self.model, self.client = openai.OpenAIError, model, openai.OpenAI(timeout=90)

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> tuple[BaseModel, Usage]:
        try:
            response = self.client.responses.parse(model=self.model, instructions=system, input=user, text_format=schema,
                                                   max_output_tokens=MAX_OUTPUT_TOKENS, store=False)
        except (self.errors, ValidationError) as error:
            raise ModelError(f"OpenAI: {type(error).__name__}") from error
        usage = Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.status != "completed" or response.output_parsed is None:
            raise ModelError(f"OpenAI gave no usable answer ({response.status})", usage)
        return response.output_parsed, usage

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, reason: str) -> Investigation:
        from openai import pydantic_responses_function_tool
        offered = [pydantic_responses_function_tool(model, name=name) for name, model in TOOLS.items()]
        items: list = [{"role": "user", "content": user}]
        for turn in range(1, MAX_AGENT_TURNS + 1):
            meter.check(len(system) + len(json.dumps([items, offered])))
            try:
                response = self.client.responses.parse(
                    model=self.model, instructions=system, input=items, text_format=Investigation, tools=offered, store=False,
                    tool_choice="none" if turn == MAX_AGENT_TURNS else "auto", include=["reasoning.encrypted_content"],
                    max_output_tokens=MAX_OUTPUT_TOKENS)
            except (self.errors, ValidationError) as error:
                raise ModelError(f"OpenAI: {type(error).__name__}") from error
            meter.add(Usage(self.model, response.usage.input_tokens, response.usage.output_tokens))
            calls = [o for o in response.output if o.type == "function_call"]
            if response.status != "completed" or (not calls and response.output_parsed is None):
                break
            if not calls:
                return response.output_parsed
            # Nothing is stored by the provider, so its reasoning is sent back in encrypted form
            items += [o.model_dump(exclude_none=True, exclude={"parsed_arguments"}) for o in response.output
                      if o.type in ("reasoning", "function_call")]
            items += [{"type": "function_call_output", "call_id": c.call_id, "output": tools.call(c.name, c.arguments)}
                      for c in calls]
        raise ModelError(f"OpenAI gave no usable answer ({response.status})")


class ClaudeModel:
    def __init__(self, model: str):
        import anthropic
        self.errors, self.model, self.client = anthropic.AnthropicError, model, anthropic.Anthropic(timeout=90)

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> tuple[BaseModel, Usage]:
        try:
            response = self.client.beta.messages.parse(
                model=self.model, max_tokens=MAX_OUTPUT_TOKENS, system=system, output_format=schema,
                output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": user}])
        except (self.errors, ValidationError, ValueError) as error:
            raise ModelError(f"Claude: {type(error).__name__}") from error
        usage = Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ModelError(f"Claude gave no usable answer ({response.stop_reason})", usage)
        return response.parsed_output, usage

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, reason: str) -> Investigation:
        from anthropic import transform_schema
        offered = [{"name": name, "description": model.__doc__, "input_schema": transform_schema(model), "strict": True}
                   for name, model in TOOLS.items()]
        messages: list = [{"role": "user", "content": user}]
        length = len(system) + len(user) + len(json.dumps(offered))
        for turn in range(1, MAX_AGENT_TURNS + 1):
            meter.check(length)
            try:
                response = self.client.beta.messages.create(
                    model=self.model, max_tokens=MAX_OUTPUT_TOKENS, system=system, messages=messages, tools=offered,
                    tool_choice={"type": "none" if turn == MAX_AGENT_TURNS else "auto"},
                    output_config={"effort": "medium",
                                   "format": {"type": "json_schema", "schema": transform_schema(Investigation)}},
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default")
            except self.errors as error:
                raise ModelError(f"Claude: {type(error).__name__}") from error
            meter.add(Usage(self.model, response.usage.input_tokens, response.usage.output_tokens))
            if response.stop_reason == "end_turn":
                texts = [b.text for b in response.content if b.type == "text"]
                try:
                    return Investigation.model_validate_json(texts[-1] if texts else "")
                except ValidationError as error:
                    raise ModelError("Claude: the answer has the wrong format") from error
            if response.stop_reason != "tool_use":       # a refusal or a cut answer can hold calls that must not run
                break
            results = [{"type": "tool_result", "tool_use_id": b.id, "content": tools.call(b.name, b.input)}
                       for b in response.content if b.type == "tool_use"]
            messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": results}]
            length += response.usage.output_tokens * 4 + len(json.dumps(results))
        raise ModelError(f"Claude gave no usable answer ({response.stop_reason})")


def get_model(provider: str):
    from business_agents.offline import OfflineModel
    classes = {"openai": OpenAIModel, "claude": ClaudeModel, "offline": OfflineModel}
    if provider not in classes:
        raise ValueError(f"LLM_PROVIDER must be one of {', '.join(classes)}, not {provider!r}")
    if MODELS[provider] not in PRICES:
        raise ValueError(f"Add the price of {MODELS[provider]} to PRICES in config.py, so its cost can be limited")
    return classes[provider](MODELS[provider])
