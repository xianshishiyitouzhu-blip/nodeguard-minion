"""Deterministic redaction helpers preventing secrets or local paths from leaking."""

from __future__ import annotations

import re

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[A-Za-z0-9._\-]+"), r"\1[REDACTED]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,})\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"(?i)((?:api_key|secret|password|private_key|token)\s*[:=]\s*[\"']?)([^\s\"',;\}]+)"), r"\1[REDACTED]"),
    (re.compile(r"\b0x[a-fA-F0-9]{64}\b"), "[REDACTED_HEX_SECRET]"),
    (re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+"), "<USER_HOME>"),
    (re.compile(r"/home/[^/\s\"']+"), "<USER_HOME>"),
]


def redact_text(value: str) -> str:
    """Scrub common API keys, bearer tokens, private hex keys, and host home paths."""
    cleaned = value
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def contains_unredacted_secret(value: str) -> bool:
    """Return True if raw secret patterns remain present in text."""
    return redact_text(value) != value
