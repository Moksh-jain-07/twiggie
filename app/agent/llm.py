import os, time, logging
from dotenv import load_dotenv
load_dotenv()
from openai import OpenAI

GROQ_BASE = "https://api.groq.com/openai/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
log = logging.getLogger("agent.llm")

def _client(base, key):
    return OpenAI(base_url=base, api_key=key)

def _status(e):
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)

def _retryable(status):
    return status in (429, 413) or (status and 500 <= status < 600)

def chat(messages, tools=None, **kw):
    groq_key = os.getenv("GROQ_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")
    groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    gemini_model = os.getenv("GEMINI_MODEL")
    start = time.time()
    # try groq
    for attempt in range(2):
        try:
            c = _client(GROQ_BASE, groq_key)
            r = c.chat.completions.create(model=groq_model, messages=messages, tools=tools, **kw)
            log.info("llm groq tokens=%s latency=%.2f", getattr(r.usage, "total_tokens", None), time.time()-start)
            return r
        except Exception as e:
            status = _status(e)
            if _retryable(status):
                if attempt == 0:
                    time.sleep(0.5)
                    continue
                break
            raise
    # fallback gemini
    c = _client(GEMINI_BASE, gemini_key)
    r = c.chat.completions.create(model=gemini_model, messages=messages, tools=tools, **kw)
    log.info("llm gemini tokens=%s latency=%.2f", getattr(r.usage, "total_tokens", None), time.time()-start)
    return r

def stream_chat(messages, tools=None, **kw):
    groq_key = os.getenv("GROQ_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")
    groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    gemini_model = os.getenv("GEMINI_MODEL")
    start = time.time()

    def _make(base, key, model):
        return _client(base, key).chat.completions.create(model=model, messages=messages, tools=tools, stream=True, **kw)

    attempts = [(GROQ_BASE, groq_key, groq_model), (GROQ_BASE, groq_key, groq_model), (GEMINI_BASE, gemini_key, gemini_model)]
    last_err = None
    for base, key, model in attempts:
        try:
            stream = _make(base, key, model)
            for chunk in stream:
                delta = chunk.choices[0].delta
                out = {}
                if delta.content:
                    out["text"] = delta.content
                if delta.tool_calls:
                    out["tool_calls"] = [
                        {"index": tc.index, "id": tc.id or "", "name": tc.function.name or "", "arguments": tc.function.arguments or ""}
                        for tc in delta.tool_calls
                    ]
                if out:
                    yield out
            log.info("llm stream %s latency=%.2f", base, time.time()-start)
            return
        except Exception as e:
            last_err = e
            status = _status(e)
            if _retryable(status):
                continue
            raise
    raise last_err
