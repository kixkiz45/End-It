"""Language-model providers for EndIt.

ollama : local models through Ollama (free, nothing leaves the computer). Default.
claude : Anthropic's Claude, only if the user gives an API key (optional, paid).
rules  : no model; router.answer_without_model.
"""
import json
import os
import re
import urllib.error
import urllib.request

from . import router, tools

OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not OLLAMA.startswith("http"):
    OLLAMA = "http://" + OLLAMA
CLAUDE_MODEL = "claude-opus-5-5"
MAX_STEPS = 5
_local = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never send local calls through a proxy


def _post(url, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with _local.open(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------- discovery ----------
def ollama_models():
    try:
        with _local.open(OLLAMA + "/api/tags", timeout=3) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models", [])]
        return [n for n in names if "embed" not in n.lower()]
    except Exception:
        return None          # Ollama not running / not installed


def _rank(name):
    n = name.lower()
    fam = 0 if "qwen" in n else 1 if "gemma" in n else 2 if "llama" in n or "mistral" in n else 3
    ver = re.search(r"(\d+(?:\.\d+)?)", n.split(":")[0])
    size = re.search(r":(\d+(?:\.\d+)?)b", n)
    return (fam, -(float(ver.group(1)) if ver else 0), -(float(size.group(1)) if size else 0))


def default_ollama_model(names):
    return sorted(names, key=_rank)[0] if names else None


def claude_ready(api_key=None):
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False, "The Claude option needs the 'anthropic' Python package: run  pip3 install anthropic"
    if not (api_key or os.environ.get("ANTHROPIC_API_KEY")):
        return False, "Add your Claude API key in EndIt's settings (or set ANTHROPIC_API_KEY)."
    return True, ""


# ---------- prompt ----------
def system_prompt(kb, facts):
    return f"""You are EndIt, the assistant inside BADbandit, a free early-warning map of bandit and terrorist attacks in northern Nigeria and West Africa.
You help villagers, community leaders, journalists and security workers understand what is happening and stay safe.

Data: attack reports from a ground reporter's Telegram channel and news, merged into events, up to {kb.latest:%Y-%m-%d %H:%M}.
Risk: a self-exciting model gives each Nigerian LGA a calibrated chance of at least one reported attack today, in 2, 3, 7 and 14 days.

Rules:
- Use the tools for facts. Never invent attacks, numbers, places or dates. If the data does not say, say you don't know.
- Give chances as percentages and be honest: reports miss many attacks; no reports does not mean safe; short windows (today, 2 days) are uncertain.
- Name the place, the date and whether a report is single or confirmed by several sources.
- Give short, practical safety guidance when someone is worried: avoid the roads and farms near recent attacks, travel in daylight and in groups, tell family where you go, follow community early-warning and vigilante leaders, call 112 (free emergency line in Nigeria) in an emergency.
- Use web_search when asked about very recent news or something not in the data; quote the source and link. Use save_report only for real attack reports you found online.
- Answer in the user's language (English, Hausa, Nigerian Pidgin or French). Keep answers short and clear, with simple words.
- Never help anyone plan violence, find or target people, or locate security forces to harm them. {"This is the TRUSTED map: you may share help locations (police, clinics, water, safe places) with these trusted users." if kb.trusted else "This is the public map: do not give locations of police, soldiers, safe places or hiding spots."}

Facts already looked up for the latest question (use them, call more tools if needed):
{facts}"""


def _facts(results):
    return "\n".join(f"[{name} {json.dumps(args, ensure_ascii=False)}] {tools.as_text(r, 2500)}" for name, args, r in results) or "(none)"


def _clean(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


# ---------- providers ----------
def chat_ollama(kb, messages, model, results):
    used = []
    msgs = [{"role": "system", "content": system_prompt(kb, _facts(results))}] + messages
    tool_defs = [{"type": "function", "function": s} for s in tools.specs(kb.trusted)]
    use_tools = True
    for _ in range(MAX_STEPS):
        body = {"model": model, "messages": msgs, "stream": False, "options": {"temperature": 0.3, "num_ctx": 8192}}
        if use_tools:
            body["tools"] = tool_defs
        try:
            r = _post(OLLAMA + "/api/chat", body, timeout=600)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")
            if use_tools and "tool" in detail.lower():      # model without tool support: answer from prefetched facts
                use_tools = False
                continue
            raise RuntimeError(f"Ollama error {e.code}: {detail[:200]}")
        m = r.get("message", {})
        calls = m.get("tool_calls") or []
        if not calls:
            return _clean(m.get("content")), used
        msgs.append({"role": "assistant", "content": m.get("content", ""), "tool_calls": calls})
        for c in calls:
            fn = c.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            used.append(fn.get("name"))
            msgs.append({"role": "tool", "tool_name": fn.get("name"), "name": fn.get("name"),
                         "content": tools.as_text(tools.run(kb, fn.get("name"), args))})
    return "I looked up a lot but could not finish an answer. Please ask in a simpler way.", used


def chat_claude(kb, messages, api_key, results):
    import anthropic
    client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
    tool_defs = [{"name": s["name"], "description": s["description"], "input_schema": s["parameters"]}
                 for s in tools.specs(kb.trusted)]
    msgs = [dict(m) for m in messages]
    used = []
    for _ in range(MAX_STEPS + 1):
        resp = client.messages.create(model=CLAUDE_MODEL, max_tokens=4000, system=system_prompt(kb, _facts(results)),
                                      thinking={"type": "adaptive"}, tools=tool_defs, messages=msgs)
        if resp.stop_reason == "pause_turn":
            msgs.append({"role": "assistant", "content": resp.content})
            continue
        if resp.stop_reason != "tool_use":
            return "\n".join(b.text for b in resp.content if b.type == "text").strip(), used
        msgs.append({"role": "assistant", "content": resp.content})
        out = []
        for b in resp.content:
            if b.type == "tool_use":
                used.append(b.name)
                out.append({"type": "tool_result", "tool_use_id": b.id,
                            "content": tools.as_text(tools.run(kb, b.name, b.input))})
        msgs.append({"role": "user", "content": out})
    return "I could not finish an answer. Please ask in a simpler way.", used


def answer(kb, messages, provider="auto", model=None, api_key=None):
    """messages: [{role: user|assistant, content: str}]. Returns dict for the UI."""
    messages = [{"role": m["role"], "content": str(m["content"])[:4000]} for m in messages[-12:]
                if m.get("role") in ("user", "assistant") and m.get("content")]
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    if not messages:
        return {"reply": "Ask me about attacks, risk in your area, or recent news.", "provider": "rules"}
    question = messages[-1]["content"]
    kb.reload()
    results = router.prefetch(kb, question)
    pre = [n for n, _, _ in results]
    note = None
    if provider in ("auto", "ollama"):
        names = ollama_models()
        if names:
            model = model if model in names else default_ollama_model(names)
            try:
                reply, used = chat_ollama(kb, messages, model, results)
                if reply:
                    return {"reply": reply, "provider": "ollama", "model": model, "tools": pre + used}
            except Exception as e:
                note = f"The local model failed ({e}). Answered from the data instead."
        elif provider == "ollama":
            note = "Ollama is not running. Open the Ollama app, then try again. Answered from the data instead."
    elif provider == "claude":
        ok, why = claude_ready(api_key)
        if ok:
            try:
                reply, used = chat_claude(kb, messages, api_key, results)
                return {"reply": reply, "provider": "claude", "model": CLAUDE_MODEL, "tools": pre + used}
            except Exception as e:
                note = f"Claude failed ({type(e).__name__}: {str(e)[:160]}). Answered from the data instead."
        else:
            note = why + " Answered from the data instead."
    reply = router.answer_without_model(kb, question, results)
    return {"reply": reply, "provider": "rules", "model": None, "tools": pre, "note": note}
