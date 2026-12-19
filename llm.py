"""OpenAI and Gemini in the shape of Anthropic's Messages API, plus plain sentences for what goes wrong.

Addresses are fixed on purpose: a key typed for one provider must never follow a *_BASE_URL setting to another host.
"""
import http.client
import json
import re
import ssl
import types
import urllib.error
import urllib.request

import certifi

NAMES = {"anthropic": "Claude", "openai": "OpenAI", "gemini": "Gemini", "deepseek": "DeepSeek"}
KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}
URLS = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com", "gemini": "https://generativelanguage.googleapis.com",
        "deepseek": "https://api.deepseek.com/anthropic"}


def client(provider, key):
    """Something with messages.create(), whoever answers."""
    if provider in ("openai", "gemini"):
        talk = _openai if provider == "openai" else _gemini
        return types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: talk(key, **k)))
    import anthropic
    return anthropic.Anthropic(api_key=key, base_url=URLS[provider], timeout=240, max_retries=1)


def tls():
    """Python from python.org has no certificates of its own on a Mac, so certifi's are added to what the system has."""
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key to another host, so it is an error instead."""
    def redirect_request(self, *a, **k):
        return None


def _post(provider, key, path, body):
    req = urllib.request.Request(URLS[provider] + path, json.dumps(body).encode(), {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=tls())).open(req, timeout=240) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        try:
            text = json.loads(text)
        except ValueError:
            pass
        raise RuntimeError(reason(provider, e.code, text, key)) from None
    except ValueError:
        raise RuntimeError(f"{NAMES[provider]} sent an answer this app cannot read. Try again.") from None
    except (OSError, http.client.HTTPException) as e:
        raise RuntimeError(reason(provider, "timeout" if isinstance(getattr(e, "reason", e), TimeoutError) else "offline")) from None


class Turn(list):
    """The blocks of one answer, plus what the provider sent, which has to go back unchanged in the next call."""
    raw = None


def _reply(provider, blocks, raw, cut):
    if cut:
        raise RuntimeError(f"The answer from {NAMES[provider]} got too long and was cut off. Ask something narrower.")
    content = Turn(types.SimpleNamespace(**b) for b in blocks)
    content.raw = raw
    return types.SimpleNamespace(content=content, stop_reason="tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")


def _tool_use(id, name, arguments):
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = {}  # the tool then says what is missing, and the model tries again
    return {"type": "tool_use", "id": id, "name": name, "input": args if isinstance(args, dict) else {}}


def _openai(key, model, max_tokens, messages, system="", tools=()):
    items = []
    for m in messages:
        c = m["content"]
        items += ([{"role": m["role"], "content": c}] if isinstance(c, str) else c.raw if m["role"] == "assistant"
                  else [{"type": "function_call_output", "call_id": r["tool_use_id"], "output": r["content"]} for r in c])
    r = _post("openai", key, "/v1/responses", {
        "model": model, "input": items, "instructions": system, "store": False, "max_output_tokens": max_tokens, "reasoning": {"effort": "medium"},
        "tools": [{"type": "function", "name": t["name"], "description": t["description"], "parameters": t["input_schema"], "strict": False} for t in tools]})
    blocks = []
    for i in r["output"]:
        if i["type"] == "message":
            blocks += [{"type": "text", "text": c["text"]} for c in i["content"] if c["type"] == "output_text"]
        elif i["type"] == "function_call":
            blocks.append(_tool_use(i["call_id"], i["name"], i["arguments"]))
    return _reply("openai", blocks, r["output"], r.get("status") == "incomplete")


def _gemini(key, model, max_tokens, messages, system="", tools=()):
    """Gemini's OpenAI-compatible endpoint. Its answer carries a thought signature that has to come back."""
    talk = [{"role": "system", "content": system}]
    for m in messages:
        c = m["content"]
        talk += ([{"role": m["role"], "content": c}] if isinstance(c, str) else [c.raw] if m["role"] == "assistant"
                 else [{"role": "tool", "tool_call_id": r["tool_use_id"], "content": r["content"]} for r in c])
    r = _post("gemini", key, "/v1beta/openai/chat/completions", {
        "model": model, "messages": talk, "max_completion_tokens": max_tokens, "reasoning_effort": "medium",
        "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]})
    msg = r["choices"][0]["message"]
    blocks = ([{"type": "text", "text": msg["content"]}] if msg.get("content") else []) + [
        _tool_use(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in msg.get("tool_calls") or []]
    return _reply("gemini", blocks, msg, r["choices"][0].get("finish_reason") == "length")


def reason(provider, code, body=None, key=None):
    """One plain sentence with the real reason. Never holds the key."""
    name = NAMES[provider]
    if code == "timeout":
        return f"{name} took too long to answer. Try again."
    if code == "offline":
        return f"{name} could not be reached. Is this computer online?"
    body = body[0] if isinstance(body, list) and body else body  # Gemini wraps its error in a list
    inner = body.get("error", body) if isinstance(body, dict) else body
    kind = str(inner.get("code")) if isinstance(inner, dict) else ""
    said = " ".join(str(inner.get("message") if isinstance(inner, dict) and inner.get("message") else inner).split())
    said = (said.replace(key, "[key]") if key else said)[:200]  # scrub first: a cut could leave half a key
    if code == 401 or code == 400 and re.search(r"valid api key|api key not valid", said, re.I):  # Gemini answers 400 to a wrong key
        return f"{name} refused this key ({code}). Copy it again, or make a new one."
    if code == 402 or kind in ("insufficient_quota", "credit_balance_exhausted") or code != 429 and re.search(r"credit|balance|billing", said, re.I):
        return f"This {name} account has no credit to use. Add some on its billing page. {name} said: {said}"
    if code == 429:
        return f"{name} says this key has reached a limit (429). It said: {said}"
    if code and code >= 500:
        return f"{name} has a problem right now ({code}). Try again later."
    return f"{name} said{f' ({code})' if code else ''}: {said}"


def explain(provider, e, key=None):
    """The same for an error the anthropic package raised."""
    import anthropic
    if isinstance(e, anthropic.APIConnectionError):
        return reason(provider, "timeout" if isinstance(e, anthropic.APITimeoutError) else "offline")
    return reason(provider, getattr(e, "status_code", None), getattr(e, "body", None) or str(e), key)
