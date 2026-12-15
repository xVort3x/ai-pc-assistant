"""Minimal Gemini client (REST, streaming). No SDK dependency.

Endpoint/auth per Google's docs: POST .../v1beta/models/{model}:streamGenerateContent?alt=sse with the key in the
`x-goog-api-key` header (never in the URL, so it can't leak into logs).
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from datetime import date
from typing import Callable, Iterator
from urllib.parse import quote

log = logging.getLogger(__name__)
BASE = "https://generativelanguage.googleapis.com/v1beta/models"
QUESTION_STARTS = {"what", "whats", "what's", "who", "whos", "who's", "whom", "whose", "when", "where", "why", "which", "how",
                   "is", "are", "was", "were", "can", "could", "does", "do", "did", "should", "would", "will", "has", "have",
                   "explain", "define", "tell", "give", "describe", "summarize", "summarise", "translate", "compare"}
_AUX = {"is", "are", "was", "were", "can", "could", "does", "do", "did", "should", "would", "will", "has", "have"}


class GeminiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def looks_like_question(q: str) -> bool:
    words = q.strip().lower().replace("?", " ? ").split()
    if len(words) < 2:
        return False
    if q.strip().endswith("?") and len(words) >= 3:
        return True
    first = words[0]
    if first in _AUX:
        return len(words) >= 4
    return first in QUESTION_STARTS and len(words) >= 3


def system_prompt(today: date | None = None) -> str:
    d = (today or date.today()).strftime("%A %d %B %Y")
    return ("You are the instant-answer engine inside a desktop launcher. Answer directly in at most about 120 words, "
            "with no preamble and no closing offer to help further. Use plain text; use short markdown lists only when they "
            f"genuinely help. If you are unsure or the answer may have changed recently, say so briefly. Today's date is {d}.")


def fix_prompt() -> str:
    return ("You are a grammar and spelling corrector inside a desktop launcher. Return ONLY the corrected text: keep the "
            "author's meaning, tone, language, wording style and line breaks; fix grammar, spelling, punctuation and "
            "capitalisation. No explanations, no quotes around it, no preface. If it is already correct, return it unchanged.")


def summarize_prompt() -> str:
    return ("You are a summarizer inside a desktop launcher. Summarize the text the user provides in a few short bullet "
            "points, then one sentence of takeaway. Keep it under about 120 words, no preamble, and do not invent facts "
            "that are not in the text.")


def explain_prompt() -> str:
    return ("You explain things inside a desktop launcher. Explain the text or code the user provides clearly and "
            "concisely: what it means, how it works, and anything important to watch out for. Use short paragraphs or "
            "bullets, under about 160 words, no preamble.")


def translate_prompt() -> str:
    return ("You are a translator inside a desktop launcher. Translate the text the user provides. If the text starts "
            "with an instruction like 'from Swahili to French', translate from that source language into that target "
            "language. If it starts with 'to French' or 'into Spanish', use that target language. Otherwise translate "
            "it into English. Return ONLY the translation, with no notes, quotes or preface. Preserve the original "
            "formatting.")


def prompt_for(mode: str, today: date | None = None) -> str:
    if mode == "fix":
        return fix_prompt()
    if mode == "sum":
        return summarize_prompt()
    if mode == "explain":
        return explain_prompt()
    if mode == "translate":
        return translate_prompt()
    return system_prompt(today)



def _friendly(status: int, body: str, model: str) -> str:
    detail = ""
    try:
        detail = json.loads(body).get("error", {}).get("message", "")
    except Exception:
        pass
    low = detail.lower()
    if status == 400 and "api key" in low:
        return "Gemini says that API key isn't valid. Check it in Settings."
    if status in (401, 403):
        return "Gemini rejected the API key, or the key isn't allowed to use this model. Check it in Settings."
    if status == 404:
        return f"Gemini doesn't know a model called “{model}”. Change the model name in Settings."
    if status == 429:
        return "Gemini's rate limit or free quota was reached. Try again in a minute."
    if status >= 500:
        return "Gemini is having trouble right now. Try again shortly."
    return f"Gemini couldn't answer ({status}). {detail}".strip()


def _texts(obj: dict) -> Iterator[str]:
    if "error" in obj:
        raise GeminiError(obj["error"].get("message", "Gemini returned an error."), obj["error"].get("code", 0))
    fb = obj.get("promptFeedback", {})
    if fb.get("blockReason"):
        raise GeminiError("Gemini declined to answer that question.")
    for cand in obj.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            if part.get("text") and not part.get("thought"):
                yield part["text"]


class GeminiClient:
    def __init__(self, api_key: str, model: str, opener: Callable = urllib.request.urlopen, timeout: float = 40.0,
                 today: Callable[[], date] = date.today):
        self.api_key, self.model, self._open, self.timeout, self._today = api_key, model, opener, timeout, today

    def request(self, question: str, mode: str = "ask") -> urllib.request.Request:
        key = mode if mode in ("fix", "sum", "explain", "translate") else "ask"
        structured = key != "ask"
        body = {"systemInstruction": {"parts": [{"text": prompt_for(key, self._today())}]},
                "contents": [{"role": "user", "parts": [{"text": question}]}],
                "generationConfig": {"maxOutputTokens": 2000 if structured else 800,
                                     "temperature": 0.1 if key == "fix" else 0.2 if structured else 0.4}}
        return urllib.request.Request(
            f"{BASE}/{quote(self.model, safe='')}:streamGenerateContent?alt=sse", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key}, method="POST")

    def stream(self, question: str, mode: str = "ask") -> Iterator[str]:
        if not self.api_key:
            raise GeminiError("No Gemini API key yet. Add one in Settings.")
        try:
            resp = self._open(self.request(question, mode), timeout=self.timeout)
        except urllib.error.HTTPError as e:
            raise GeminiError(_friendly(e.code, e.read().decode("utf-8", "replace"), self.model), e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise GeminiError("Can't reach Gemini. Check your internet connection.") from None
        got = False
        with resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    obj = json.loads(payload)
                except ValueError:
                    continue
                for t in _texts(obj):
                    got = True
                    yield t
        if not got:
            raise GeminiError("Gemini sent an empty answer. Try rephrasing.")

    def generate(self, question: str, mode: str = "ask") -> str:
        return "".join(self.stream(question, mode))
