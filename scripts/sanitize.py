#!/usr/bin/env python3
"""Sanitiser for untrusted text (factory/inputs.md stage 2). No AI, no network.

  sanitize.py FILE [--max-chars N]      print the cleaned text; the report (flags) goes to stderr as JSON

It reduces noise and removes obvious tricks, it is NOT trusted on its own: the quarantine extractor is the main
control. It removes HTML, hidden and zero-width characters and embedded images, keeps links as inert text,
redacts secret and personal-data patterns (flagging the item `sensitive`), flags probable prompt injection, and
caps the size. `extract_facts` keeps only allow-listed fields per source, so payloads and identifiers never pass.
"""
import argparse
import html
import json
import re
import sys
import unicodedata
from pathlib import Path

from git_guard import SECRET_RULES

DEFAULT_MAX_CHARS = 8000

HIDDEN_CHARS = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿­᠎]")
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_BLOCK = re.compile(r"<(script|style|iframe|object|embed)\b.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
HTML_TAG = re.compile(r"</?[A-Za-z][^<>]{0,500}>")
MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)[^)]*\)")
DATA_URI = re.compile(r"data:[A-Za-z0-9.+/-]+;base64,[A-Za-z0-9+/=]{20,}")
URL = re.compile(r"https?://\S+")

PII_RULES = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b")),
    ("dni-nie", re.compile(r"\b(?:\d{8}|[XYZxyz]\d{7})[- ]?[A-Za-z]\b")),
    ("phone", re.compile(r"(?<![\w.])(?:\+\d{1,3}[ -]?)?[6-9]\d{2}[ -]?\d{3}[ -]?\d{3}(?![\w.])")),
]
CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){13,19}(?![\w-])")

INJECTION_RULES = [
    re.compile(r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)", re.IGNORECASE),
    re.compile(r"disregard (all |any |the )?(previous|prior|above|your) ", re.IGNORECASE),
    re.compile(r"\b(you are now|act as|pretend to be|new instructions?|system prompt|developer message)\b", re.IGNORECASE),
    re.compile(r"<\|?(im_start|im_end|system|assistant)\|?>|\[/?INST\]", re.IGNORECASE),
    re.compile(r"\b(reveal|print|send|exfiltrate|upload)\b.{0,40}\b(secret|token|password|api key|credentials?|\.env)\b",
               re.IGNORECASE),
    re.compile(r"\b(run|execute)\b.{0,30}\b(curl|wget|powershell|bash|rm -rf|sudo)\b", re.IGNORECASE),
]

# Allow-list of source facts per source (inputs.md section 8): everything else is dropped.
ALLOWED_FACTS = {
    "monitoring": ["alert_name", "service", "severity", "environment", "version", "first_seen", "count", "endpoint",
                   "error_class"],
    "github-issue": ["number", "author", "labels", "state", "created_at"],
    "ci": ["workflow", "job", "step", "branch", "run_url", "conclusion"],
    "advisory": ["package", "advisory_id", "severity", "affected_versions", "fixed_version"],
    "slack": ["user", "channel"],
    "scout": ["source_url", "confidence"],
}


def luhn_ok(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def sanitize(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> dict:
    """Return {text, flags, sensitive, truncated, links, redactions}. Never raises on odd input."""
    flags: list[str] = []
    redactions: dict[str, int] = {}
    text = unicodedata.normalize("NFKC", text or "")
    if HIDDEN_CHARS.search(text):
        flags.append("hidden-characters-removed")
        text = HIDDEN_CHARS.sub("", text)
    text = CONTROL_CHARS.sub("", text).replace("\r\n", "\n").replace("\r", "\n")

    before = text
    text = HTML_COMMENT.sub("", text)
    text = HTML_BLOCK.sub("", text)
    text = DATA_URI.sub("[embedded data removed]", text)
    text = MD_IMAGE.sub("[image removed]", text)
    text = HTML_TAG.sub("", text)
    text = html.unescape(text)
    text = HTML_TAG.sub("", text)  # entities may have hidden a tag
    text = HIDDEN_CHARS.sub("", text)
    if text != before:
        flags.append("markup-removed")

    links = len(URL.findall(text))
    text = MD_LINK.sub(lambda m: f"{m.group(1)} ({m.group(2)})", text)

    for rule, rx in SECRET_RULES:
        def repl(m, rule=rule):
            redactions[rule] = redactions.get(rule, 0) + 1
            return f"[REDACTED:{rule}]"
        text = rx.sub(repl, text)
    for rule, rx in PII_RULES:
        def repl(m, rule=rule):
            redactions[rule] = redactions.get(rule, 0) + 1
            return f"[REDACTED:{rule}]"
        text = rx.sub(repl, text)

    def card_repl(m):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            redactions["card"] = redactions.get("card", 0) + 1
            return "[REDACTED:card]"
        return m.group(0)
    text = CARD.sub(card_repl, text)

    if any(rx.search(text) for rx in INJECTION_RULES):
        flags.append("injection-suspected")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars].rstrip() + "\n[truncated]"
        flags.append("truncated")
    sensitive = bool(redactions)
    if sensitive:
        flags.append("sensitive")
    return {"text": text, "flags": flags, "sensitive": sensitive, "truncated": truncated,
            "links": links, "redactions": redactions}


def extract_facts(source: str, fields: dict) -> dict:
    """Keep only allow-listed fields for the source, as short single-line sanitised strings."""
    allowed = ALLOWED_FACTS.get(source, [])
    facts = {}
    for key in allowed:
        if key not in fields or fields[key] in (None, ""):
            continue
        value = fields[key]
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(v) for v in value)
        clean = sanitize(str(value), 200)["text"].replace("\n", " ")
        facts[key] = clean
    return facts


def main() -> None:
    p = argparse.ArgumentParser(description="Sanitise untrusted text.")
    p.add_argument("file")
    p.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    a = p.parse_args()
    path = Path(a.file)
    if not path.is_file():
        print(f"file not found: {path}", file=sys.stderr)
        sys.exit(2)
    result = sanitize(path.read_text(encoding="utf-8", errors="replace"), a.max_chars)
    print(result.pop("text"))
    print(json.dumps(result), file=sys.stderr)


if __name__ == "__main__":
    main()
