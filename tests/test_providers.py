"""The OpenAI and Claude adapters against a local server that records the request. No call leaves this computer."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import sample

from business_agents.investigation import Toolbox
from business_agents.llm import ClaudeModel, ModelError, OpenAIModel, get_model
from business_agents.schemas import Investigation, Invoice

ANSWER = {"cause": {"text": "No order.", "evidence": ["F1"]}, "findings": [], "next_step": "ask_buyer", "email_subject": None,
          "email_body": None}


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        reply, replies, request, requests, status = {}, [], {}, [], 200

        def do_POST(self):
            Handler.request = {"path": self.path, "headers": dict(self.headers),
                               "body": json.loads(self.rfile.read(int(self.headers["Content-Length"])))}
            Handler.requests.append(Handler.request["body"])
            body = json.dumps(Handler.replies.pop(0) if Handler.replies else Handler.reply).encode()
            self.send_response(Handler.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, args=(0.05,), daemon=True).start()
    url = f"http://127.0.0.1:{http.server_port}"
    for name, value in {"OPENAI_API_KEY": "test", "OPENAI_BASE_URL": url, "ANTHROPIC_API_KEY": "test",
                        "ANTHROPIC_BASE_URL": url}.items():
        monkeypatch.setenv(name, value)
    yield Handler
    http.shutdown()


def openai_reply(status="completed", text=None):
    return {"id": "r", "object": "response", "created_at": 0, "status": status, "model": "m", "parallel_tool_calls": True,
            "tool_choice": "auto", "tools": [], "output": [] if text is None else [
                {"id": "o", "type": "message", "role": "assistant", "status": "completed",
                 "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


def claude_reply(stop="end_turn", text=None):
    return {"id": "m", "type": "message", "role": "assistant", "model": "m", "stop_reason": stop, "stop_sequence": None,
            "content": [] if text is None else [{"type": "text", "text": text}],
            "usage": {"input_tokens": 100, "output_tokens": 20}}


def test_openai(server):
    server.reply = openai_reply(text=json.dumps(ANSWER))
    answer, usage = OpenAIModel("gpt-6.1-terra").generate("rules", "question", Investigation)
    assert answer.cause.evidence == ["F1"]
    assert (usage.input_tokens, usage.output_tokens) == (100, 20) and usage.cost_usd == pytest.approx(0.0002)
    body = server.request["body"]
    assert server.request["path"] == "/responses" and body["store"] is False
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"] is True


def test_claude(server):
    server.reply = claude_reply(text=json.dumps(ANSWER))
    answer, usage = ClaudeModel("claude-opus-5-6").generate("rules", "question", Investigation)
    assert answer.next_step == "ask_buyer" and usage.cost_usd == pytest.approx(0.0008)
    body = server.request["body"]
    assert body["fallbacks"] == "default" and body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize("adapter, model, reply", [
    (OpenAIModel, "gpt-6.1-terra", openai_reply("incomplete")),
    (ClaudeModel, "claude-opus-5-6", claude_reply("refusal")),
    (ClaudeModel, "claude-opus-5-6", claude_reply("schema_enforcement_failed")),
])
def test_an_unusable_answer_is_an_error_with_its_cost(server, adapter, model, reply):
    server.reply = reply
    with pytest.raises(ModelError) as error:
        adapter(model).generate("rules", "question", Investigation)
    assert error.value.usage.input_tokens == 100


@pytest.mark.parametrize("adapter, model", [(OpenAIModel, "gpt-6.1-terra"), (ClaudeModel, "claude-opus-5-6")])
def test_a_refused_request_does_not_show_the_reply(server, adapter, model):
    server.status, server.reply = 401, {"error": {"type": "authentication_error", "message": "secret detail"}}
    with pytest.raises(ModelError) as error:
        adapter(model).generate("rules", "question", Investigation)
    server.status = 200
    assert "secret" not in str(error.value) and "AuthenticationError" in str(error.value)


@pytest.mark.parametrize("provider, key, expected", [("", "", "offline"), ("", "a-key", "openai"), ("claude", "a-key", "claude")])
def test_default_provider(monkeypatch, provider, key, expected):
    from business_agents import config
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("OPENAI_API_KEY", key)
    settings = {"__file__": config.__file__, "__name__": "settings"}
    exec(open(config.__file__, encoding="utf-8").read(), settings)
    assert settings["PROVIDER"] == expected


def test_unknown_provider():
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        get_model("other")


# ---------- The investigation agent ----------

SEARCH = {"po_number": "PO-1001"}


class Meter:
    def __init__(self):
        self.checks, self.cost = [], 0

    def check(self, characters):
        self.checks.append(characters)

    def add(self, usage):
        self.cost += usage.cost_usd


@pytest.fixture
def tools(service):
    return Toolbox(service.store, Invoice(**sample("clean")["fields"], sort_code=None, account_number=None), [])


def investigate(model, tools):
    meter = Meter()
    return model.investigate("rules", "question", tools, meter, "missing_po"), meter


def openai_call():
    reply = openai_reply()
    reply["output"] = [{"id": "rs", "type": "reasoning", "summary": [], "encrypted_content": "abc"},
                       {"id": "f", "type": "function_call", "call_id": "c1", "name": "purchase_order", "status": "completed",
                        "arguments": json.dumps(SEARCH)}]
    return reply


def claude_call():
    return {**claude_reply("tool_use"), "content": [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "c1", "name": "purchase_order", "input": SEARCH}]}


def test_openai_agent(server, tools):
    server.replies = [openai_call(), openai_reply(text=json.dumps(ANSWER))]
    answer, meter = investigate(OpenAIModel("gpt-6.1-terra"), tools)
    assert answer.next_step and tools.calls[0]["id"] == "T1" and meter.cost == pytest.approx(0.0004)
    first, second = server.requests
    assert len(first["tools"]) == 4 and all(t["strict"] for t in first["tools"]) and first["store"] is False
    kinds = [i.get("type", i.get("role")) for i in second["input"]]
    assert kinds == ["user", "reasoning", "function_call", "function_call_output"]
    assert second["input"][1]["encrypted_content"] == "abc" and "£162.60" in second["input"][3]["output"]
    assert meter.checks[1] > meter.checks[0]


def test_claude_agent(server, tools):
    server.replies = [claude_call(), claude_reply(text=json.dumps(ANSWER))]
    answer, _ = investigate(ClaudeModel("claude-opus-5-6"), tools)
    assert answer.next_step and tools.calls[0]["id"] == "T1"
    first, second = server.requests
    assert len(first["tools"]) == 4 and all(t["strict"] for t in first["tools"])
    assert [b["type"] for b in second["messages"][1]["content"]] == ["thinking", "tool_use"]
    assert second["messages"][1]["content"][0]["signature"] == "sig"
    assert "£162.60" in second["messages"][2]["content"][0]["content"]


@pytest.mark.parametrize("adapter, model, call", [
    (OpenAIModel, "gpt-6.1-terra", openai_call), (ClaudeModel, "claude-opus-5-6", claude_call)])
def test_an_agent_that_never_stops_is_stopped(server, tools, adapter, model, call):
    server.reply = call()
    with pytest.raises(ModelError):
        investigate(adapter(model), tools)
    assert len(server.requests) == 5
    choice = server.requests[-1]["tool_choice"]
    assert (choice if isinstance(choice, str) else choice["type"]) == "none"


def test_calls_of_a_refused_answer_do_not_run(server, tools):
    server.reply = {**claude_call(), "stop_reason": "refusal"}
    with pytest.raises(ModelError):
        ClaudeModel("claude-opus-5-6").investigate("rules", "question", tools, Meter(), "missing_po")
    assert not tools.calls
