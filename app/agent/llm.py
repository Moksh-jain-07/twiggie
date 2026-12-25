import os, time, logging
from openai import OpenAI

GROQ_BASE = "https://api.groq.com/openai/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
log = logging.getLogger("agent.llm")

def _client(base, key):
    return OpenAI(base_url=base, api_key=key)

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
            status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
            if status in (429, 413) or (status and 500 <= status < 600):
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
