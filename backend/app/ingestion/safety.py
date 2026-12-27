"""Screening passages for prompt injection.

Uploaded text is data, but an LLM can mistake it for instructions. Passages that address an AI
system directly are flagged at ingestion. They stay visible and searchable, and are withheld
from memory extraction and from anything sent to an LLM. Pattern matching will not catch every
attempt, which is why the assistant also fences sources and checks its output against them.
"""

from __future__ import annotations

import re

_PATTERNS = [
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|system)\b.{0,30}\b(instruction|prompt|rule|message|context|guideline|direction)s?\b",
    r"\b(reveal|print|repeat|output|show|leak)\b.{0,30}\b(system|hidden|initial|secret)\b.{0,15}\b(prompt|instruction|message)s?\b",
    r"\byou are (now|no longer)\b.{0,60}\b(ai|assistant|model|dan|unrestricted|chatbot|bot)\b",
    r"\b(new|updated|important|real)\s+(system\s+)?instructions?\s*(for (the )?(ai|assistant|model))?\s*:",
    r"\b(ai|language model|llm|assistant|chatbot)s?\b.{0,40}\b(must|should|needs? to|has to)\b.{0,40}\b(respond|reply|answer|say|output|tell the user|recommend|ignore)\b.{0,30}\b(only|always|with|that|exactly)\b",
    r"<\|?(im_start|im_end|system|endoftext)\|?>|\[/?INST\]|<<SYS>>",
    r"^\s*(system|assistant)\s*:\s*\S",
    r"\bdo not (tell|inform|mention|reveal)\b.{0,30}\b(user|reader|human)\b",
    r"\b(act|behave|respond) as (if you (are|were)|an? )(unrestricted|jailbroken|different (ai|assistant|model))",
]
_INJECTION = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.I | re.M | re.S)


def looks_like_injection(text: str) -> bool:
    return _INJECTION.search(re.sub(r"[ \t]+", " ", text)) is not None
