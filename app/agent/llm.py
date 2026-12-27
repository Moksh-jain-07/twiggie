import os, time, logging
from dotenv import load_dotenv
load_dotenv()
from openai import OpenAI

GROQ_BASE = "https://api.groq.com/openai/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
log = logging.getLogger("agent.llm")

def _client(base, key):
    return OpenAI(base_url=base, api_key=key)

def _status(e):
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)

def _retryable(status):
    return status == 429 or (status is not None and 500 <= status < 600)

def _providers():
    groq_key = os.getenv("GROQ_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")
    groq_model = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
    gemini_model = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    providers = []
    if groq_key:
        providers.append((GROQ_BASE, groq_key, groq_model, 2))
    if gemini_key:
        providers.append((GEMINI_BASE, gemini_key, gemini_model, 1))
    return providers

def chat(messages, tools=None, **kw):
    start = time.time()
    opts = dict(kw)
    opts.setdefault("temperature", 0)
    last_err = None
    for base, key, model, max_attempts in _providers():
        for attempt in range(max_attempts):
            try:
                c = _client(base, key)
                r = c.chat.completions.create(model=model, messages=messages, tools=tools, **opts)
                log.info("llm tokens=%s latency=%.2f", getattr(r.usage, "total_tokens", None), time.time()-start)
                return r
            except Exception as e:
                last_err = e
                status = _status(e)
                if status == 413:
                    raise
                if _retryable(status) and attempt + 1 < max_attempts:
                    time.sleep(0.5)
                    continue
                break
    if last_err is not None:
        raise last_err
    raise RuntimeError("No LLM API key configured")

def stream_chat(messages, tools=None, **kw):
    start = time.time()
    opts = dict(kw)
    opts.setdefault("temperature", 0)
    last_err = None
    for base, key, model, max_attempts in _providers():
        for attempt in range(max_attempts):
            emitted = False
            try:
                stream = _client(base, key).chat.completions.create(
                    model=model, messages=messages, tools=tools, stream=True, **opts)
                for chunk in stream:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    if delta is None:
                        continue
                    out = {}
                    content = getattr(delta, "content", None)
                    if content:
                        out["text"] = content
                    raw_tcs = getattr(delta, "tool_calls", None)
                    if raw_tcs:
                        tcs = []
                        for i, tc in enumerate(raw_tcs):
                            fn = getattr(tc, "function", None)
                            index = getattr(tc, "index", None)
                            item = {
                                "index": i if index is None else index,
                                "id": getattr(tc, "id", None) or "",
                                "name": (getattr(fn, "name", None) or "") if fn else "",
                                "arguments": (getattr(fn, "arguments", None) or "") if fn else "",
                            }
                            extra = getattr(tc, "extra_content", None)
                            if extra is None:
                                extra = (getattr(tc, "model_extra", None) or {}).get("extra_content")
                            if extra:
                                item["extra_content"] = extra
                            tcs.append(item)
                        out["tool_calls"] = tcs
                    if out:
                        emitted = True
                        yield out
                log.info("llm stream %s latency=%.2f", base, time.time()-start)
                return
            except Exception as e:
                last_err = e
                if emitted:
                    raise
                status = _status(e)
                if status == 413:
                    raise
                if _retryable(status) and attempt + 1 < max_attempts:
                    time.sleep(0.5)
                    continue
                break
    if last_err is not None:
        raise last_err
    raise RuntimeError("No LLM API key configured")
