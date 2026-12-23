"""The connection to the language model.

The agent talks to the model only through four methods (start, reply, add_reply, add_tool_results,
add_user_note), so tests can use a scripted fake model and no API key. GeminiLLM is the real one.

Gemini models change often, so the client asks the API which models this key can use and picks the
first one from the preference list in config/settings.toml ([agent] models).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)


@dataclass
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass
class LLMReply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None               # the provider's own message, sent back unchanged in the next turn


class LLMError(RuntimeError):
    """The model could not be reached or gave no usable reply."""


class GeminiLLM:
    RETRY_CODES = {429, 500, 503}      # wait and try again
    SWITCH_CODES = {403, 404}          # this model cannot be used with this key: try the next model

    def __init__(self, api_key: str, models: list[str], temperature: float = 0.0,
                 max_retries: int = 5, retry_wait: float = 5.0, probe_wait: float = 20.0):
        if not api_key:
            raise LLMError("No Gemini API key. In Colab, add GEMINI_API_KEY under Secrets (the key icon).")
        from google import genai
        from google.genai import types
        self._types = types
        self.client = genai.Client(api_key=api_key)
        self.temperature = temperature
        self.max_retries, self.retry_wait, self.probe_wait = max_retries, retry_wait, probe_wait
        self.calls = 0
        self.skipped: dict[str, str] = {}
        self.model = self.pick_model(models)

    def pick_model(self, preferred: list[str]) -> str:
        """The first model in the list that is offered to this key AND answers a one-line test request.

        Listing is not enough: a listed model can still refuse new users (404) or have no free quota (429).
        A 429 gets one more try after probe_wait seconds, because it may only be the per-minute limit.
        """
        available = {m.name.split("/")[-1] for m in self.client.models.list()}
        candidates = [name for name in preferred if name in available]
        for name in preferred:
            if name not in available:
                self.skipped[name] = "not offered to this key"
        for i, name in enumerate(candidates):
            ok, why = self._probe(name)
            if ok:
                self.fallbacks = candidates[i + 1:]
                return name
            self.skipped[name] = why
        flash = sorted(n for n in available if "flash" in n and not any(x in n for x in ("tts", "live", "image", "audio")))
        raise LLMError(f"No usable model. Tried: {self.skipped}. Flash models offered to this key: {flash[:10]}")

    def _probe(self, name: str) -> tuple[bool, str]:
        from google.genai import errors
        for attempt in range(2):
            try:
                self.calls += 1
                self.client.models.generate_content(model=name, contents="Reply with the word OK.")
                return True, ""
            except errors.APIError as err:
                why = f"{err.code}: {(err.message or '')[:160]}"
                if err.code == 429 and attempt == 0:
                    log.warning("%s answered 429 to the test request; waiting %.0f s and trying once more", name, self.probe_wait)
                    time.sleep(self.probe_wait)
                    continue
                return False, why
        return False, "no answer"

    # ---- message handling ----
    def start(self, question: str) -> list:
        t = self._types
        return [t.Content(role="user", parts=[t.Part.from_text(text=question)])]

    def add_reply(self, history: list, reply: LLMReply) -> list:
        return history + [reply.raw]

    def add_tool_results(self, history: list, calls: list[ToolCall], results: list[dict]) -> list:
        t = self._types
        parts = [t.Part(function_response=t.FunctionResponse(id=c.id, name=c.name, response=r))
                 for c, r in zip(calls, results)]
        return history + [t.Content(role="user", parts=parts)]

    def add_user_note(self, history: list, text: str) -> list:
        t = self._types
        return history + [t.Content(role="user", parts=[t.Part.from_text(text=text)])]

    # ---- one model turn ----
    def reply(self, history: list, system: str, tools: list[dict], allow_tools: bool = True) -> LLMReply:
        t = self._types
        config = t.GenerateContentConfig(
            system_instruction=system,
            temperature=self.temperature,
            tools=[t.Tool(function_declarations=[
                t.FunctionDeclaration(name=d["name"], description=d["description"], parameters_json_schema=d["parameters"])
                for d in tools])],
            tool_config=t.ToolConfig(function_calling_config=t.FunctionCallingConfig(mode="AUTO" if allow_tools else "NONE")),
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
        )
        response = self._generate(history, config)
        candidate = (response.candidates or [None])[0]
        content = getattr(candidate, "content", None)
        if content is None or not content.parts:
            reason = getattr(candidate, "finish_reason", "no candidate")
            raise LLMError(f"The model returned no content (finish reason: {reason})")
        calls = [ToolCall(name=fc.name, args=dict(fc.args or {}), id=fc.id) for fc in (response.function_calls or [])]
        text = "".join(p.text for p in content.parts if p.text and not p.thought)
        return LLMReply(text=text.strip(), tool_calls=calls, raw=content)

    def _generate(self, history, config):
        from google.genai import errors
        wait = self.retry_wait
        for attempt in range(self.max_retries + 1):
            try:
                self.calls += 1
                return self.client.models.generate_content(model=self.model, contents=history, config=config)
            except errors.APIError as err:
                give_up_on_model = err.code in self.SWITCH_CODES or (err.code == 429 and attempt == self.max_retries)
                if give_up_on_model and getattr(self, "fallbacks", None):
                    old, self.model = self.model, self.fallbacks.pop(0)
                    self.skipped[old] = f"{err.code} during the run: {(err.message or '')[:120]}"
                    log.warning("%s stopped working (%s); switching to %s", old, err.code, self.model)
                    return self._generate(history, config)
                if err.code not in self.RETRY_CODES or attempt == self.max_retries:
                    raise LLMError(f"Gemini API error {err.code} ({self.model}): {err.message}") from err
                log.warning("Gemini API %s (%s): %s | waiting %.0f s before retry %d",
                            err.code, self.model, (err.message or "")[:100], wait, attempt + 1)
                time.sleep(wait)
                wait = min(wait * 2, 60)
        raise LLMError("unreachable")
