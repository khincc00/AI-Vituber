"""LLMs that can look things up on the internet while answering (for a "never outdated" Khin).

- GeminiSearchLLM: Gemini native API (generativelanguage.googleapis.com) with the
  `google_search` grounding tool. The OpenAI-compatible Gemini endpoint cannot do grounding,
  so this talks to the native streamGenerateContent endpoint directly.
- XAISearchLLM: xAI Grok through the Responses API (/v1/responses) with the server-side
  `web_search` and `x_search` tools (the old Live Search `search_parameters` was retired by
  xAI and returns 410).

Both stream plain text, try their fallback models on rate limits, and hand the request to
`fallback_llm` (another StatelessLLM, e.g. Grok -> Groq) when the provider fails.
"""

import json
from typing import Any, AsyncIterator, Dict, List

import httpx
from loguru import logger

from .stateless_llm_interface import StatelessLLMInterface
from .openai_compatible_llm import _text_only

# Give up on a provider if nothing arrives for this long (live stream must not stall).
FIRST_BYTE_TIMEOUT = 20.0


class _Fallback(Exception):
    """This provider failed; let the fallback LLM answer."""


def _parts_of(content: Any) -> List[Dict[str, Any]]:
    """OpenAI-style message content -> list of {"type": "text"|"image", ...}."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for p in content or []:
        if not isinstance(p, dict):
            continue
        if p.get("type") == "text" and p.get("text"):
            out.append({"type": "text", "text": p["text"]})
        elif p.get("type") == "image_url":
            url = (p.get("image_url") or {}).get("url", "")
            if url.startswith("data:") and ";base64," in url:
                mime, data = url[5:].split(";base64,", 1)
                out.append({"type": "image", "mime": mime, "data": data, "url": url})
    return out


async def _sse_lines(resp: httpx.Response) -> AsyncIterator[Dict[str, Any]]:
    async for line in resp.aiter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except ValueError:
            continue


class GeminiSearchLLM(StatelessLLMInterface):
    def __init__(self, model: str, llm_api_key: str, fallback_models: List[str] | None = None,
                 temperature: float = 1.0, thinking_budget: int | None = 0, google_search: bool = True,
                 base_url: str = "https://generativelanguage.googleapis.com/v1beta", **_):
        self.model = model
        self.key = llm_api_key
        self.fallback_models = list(fallback_models or [])
        self.temperature = temperature
        self.thinking_budget = thinking_budget
        self.google_search = google_search
        # the OpenAI-compatible base_url in conf.yaml is for the other client; use the native API
        self.base = "https://generativelanguage.googleapis.com/v1beta"
        self.support_tools = False
        self.fallback_llm: StatelessLLMInterface | None = None
        logger.info(f"Initialized GeminiSearchLLM: {model} (google_search={google_search})")

    def _body(self, messages: List[Dict[str, Any]], system: str | None) -> Dict[str, Any]:
        contents: List[Dict[str, Any]] = []
        sys_texts = [system] if system else []
        for m in messages:
            role = m.get("role")
            if role == "system":
                sys_texts += [p["text"] for p in _parts_of(m.get("content")) if p["type"] == "text"]
                continue
            g_role = "model" if role == "assistant" else "user"
            parts = []
            for p in _parts_of(m.get("content")):
                if p["type"] == "text":
                    parts.append({"text": p["text"]})
                else:
                    parts.append({"inline_data": {"mime_type": p["mime"], "data": p["data"]}})
            if not parts:
                continue
            if contents and contents[-1]["role"] == g_role:
                contents[-1]["parts"] += parts          # Gemini wants alternating roles
            else:
                contents.append({"role": g_role, "parts": parts})
        if contents and contents[0]["role"] == "model":
            contents.insert(0, {"role": "user", "parts": [{"text": "(mulai)"}]})
        body: Dict[str, Any] = {"contents": contents, "generationConfig": {"temperature": self.temperature}}
        if self.thinking_budget is not None:
            body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": self.thinking_budget}
        if sys_texts:
            body["system_instruction"] = {"parts": [{"text": "\n\n".join(sys_texts)}]}
        if self.google_search:
            body["tools"] = [{"google_search": {}}]
        return body

    async def _stream(self, model: str, body: Dict[str, Any]) -> AsyncIterator[str]:
        url = f"{self.base}/models/{model}:streamGenerateContent?alt=sse"
        timeout = httpx.Timeout(60.0, connect=10.0, read=FIRST_BYTE_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, json=body, headers={"x-goog-api-key": self.key}) as resp:
                if resp.status_code == 429:
                    raise RateLimited(await resp.aread())
                if resp.status_code >= 400:
                    raise _Fallback(f"HTTP {resp.status_code}: {(await resp.aread())[:300]!r}")
                searched = False
                async for ev in _sse_lines(resp):
                    for cand in ev.get("candidates", []):
                        gm = cand.get("groundingMetadata") or {}
                        if gm.get("webSearchQueries") and not searched:
                            searched = True
                            logger.info(f"Gemini searched Google: {gm.get('webSearchQueries')}")
                        for part in (cand.get("content") or {}).get("parts", []):
                            if part.get("text") and not part.get("thought"):
                                yield part["text"]

    async def chat_completion(self, messages: List[Dict[str, Any]], system: str = None,
                              tools: List[Dict[str, Any]] = None) -> AsyncIterator[str]:
        body = self._body(messages, system)
        models = [self.model] + [m for m in self.fallback_models if m != self.model]
        for i, model in enumerate(models):
            sent = False
            try:
                async for text in self._stream(model, body):
                    sent = True
                    yield text
                return
            except RateLimited:
                logger.warning(f"Gemini {model} rate limited" + (", trying next model" if i + 1 < len(models) else ""))
                if i + 1 < len(models):
                    continue
            except (_Fallback, httpx.HTTPError) as e:
                logger.warning(f"Gemini {model} failed: {e}")
                if sent:
                    return
            break
        if self.fallback_llm is not None:
            logger.warning("Gemini unavailable, switching to fallback LLM")
            async for item in self.fallback_llm.chat_completion(messages, system, tools=tools):
                yield item


class RateLimited(Exception):
    pass


class XAISearchLLM(StatelessLLMInterface):
    def __init__(self, model: str, llm_api_key: str, fallback_models: List[str] | None = None,
                 temperature: float = 1.0, base_url: str = "https://api.x.ai/v1",
                 web_search: bool = True, x_search: bool = True, **_):
        self.model = model
        self.key = llm_api_key
        self.fallback_models = list(fallback_models or [])
        self.temperature = temperature
        self.base = base_url.rstrip("/")
        self.tools = ([{"type": "web_search"}] if web_search else []) + ([{"type": "x_search"}] if x_search else [])
        self.support_tools = False
        self.fallback_llm: StatelessLLMInterface | None = None
        logger.info(f"Initialized XAISearchLLM: {model} (tools={[t['type'] for t in self.tools]})")

    def _input(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for m in messages:
            role = m.get("role")
            if role not in ("user", "assistant", "system"):
                continue
            parts = _parts_of(m.get("content"))
            if role == "assistant":
                text = "".join(p["text"] for p in parts if p["type"] == "text")
                if text:
                    out.append({"role": "assistant", "content": text})
                continue
            content = []
            for p in parts:
                if p["type"] == "text":
                    content.append({"type": "input_text", "text": p["text"]})
                else:
                    content.append({"type": "input_image", "image_url": p["url"]})
            if content:
                out.append({"role": role, "content": content})
        return out

    async def _stream(self, model: str, body: Dict[str, Any]) -> AsyncIterator[str]:
        timeout = httpx.Timeout(90.0, connect=10.0, read=FIRST_BYTE_TIMEOUT + 10)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", f"{self.base}/responses", json={**body, "model": model},
                                     headers={"Authorization": f"Bearer {self.key}"}) as resp:
                if resp.status_code == 429:
                    raise RateLimited(await resp.aread())
                if resp.status_code >= 400:
                    raise _Fallback(f"HTTP {resp.status_code}: {(await resp.aread())[:300]!r}")
                async for ev in _sse_lines(resp):
                    t = ev.get("type", "")
                    if t == "response.output_text.delta" and ev.get("delta"):
                        yield ev["delta"]
                    elif t.endswith("_call.in_progress") or t.endswith("search_call.searching"):
                        logger.info(f"Grok is searching ({t})")
                    elif t in ("response.failed", "error"):
                        raise _Fallback(str(ev)[:300])

    async def chat_completion(self, messages: List[Dict[str, Any]], system: str = None,
                              tools: List[Dict[str, Any]] = None) -> AsyncIterator[str]:
        body: Dict[str, Any] = {"input": self._input(messages), "stream": True, "temperature": self.temperature}
        if system:
            body["instructions"] = system
        if self.tools:
            body["tools"] = self.tools
        models = [self.model] + [m for m in self.fallback_models if m != self.model]
        for i, model in enumerate(models):
            sent = False
            try:
                async for text in self._stream(model, body):
                    sent = True
                    yield text
                return
            except RateLimited:
                if i + 1 < len(models):
                    continue
            except (_Fallback, httpx.HTTPError) as e:
                logger.warning(f"Grok {model} failed: {e}")
                if sent:
                    return
                if i + 1 < len(models):
                    continue
            break
        if self.fallback_llm is not None:
            logger.warning("Grok unavailable, switching to fallback LLM")
            async for item in self.fallback_llm.chat_completion(_text_only(messages), system, tools=tools):
                yield item
