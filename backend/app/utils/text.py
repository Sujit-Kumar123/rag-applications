"""Text utilities: normalisation, sentence splitting, hashing, fuzzy quote matching."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher

_WS = re.compile(r"[ \t\u00a0\u2000-\u200b]+")
_MULTI_NL = re.compile(r"\n{3,}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
# Split after sentence-final punctuation followed by whitespace + capital/digit/quote;
# fragments ending in a known abbreviation are merged back afterwards.
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
_ABBREVIATIONS = {
    "e.g.",
    "i.e.",
    "etc.",
    "vs.",
    "mr.",
    "mrs.",
    "ms.",
    "dr.",
    "prof.",
    "inc.",
    "ltd.",
    "co.",
    "no.",
    "fig.",
    "sec.",
    "approx.",
    "st.",
    "jr.",
    "sr.",
}
_TOKEN = re.compile(r"\w+", re.UNICODE)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_text(text: str) -> str:
    """Normalise unicode, strip control chars, fix hyphenated line breaks, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    lines = [_WS.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_NL.sub("\n\n", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        # Treat single newlines inside list-like paragraphs as boundaries.
        for line in para.split("\n"):
            line = line.strip()
            if not line:
                continue
            parts = [s.strip() for s in _SENT_SPLIT.split(line) if s.strip()]
            merged: list[str] = []
            for part in parts:
                if merged and merged[-1].split()[-1].lower() in _ABBREVIATIONS:
                    merged[-1] = f"{merged[-1]} {part}"
                else:
                    merged.append(part)
            sentences.extend(merged)
    return sentences


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


def estimate_tokens(text: str) -> int:
    """Cheap, provider-agnostic token estimate (~4 chars/token)."""
    return max(1, len(text) // 4)


def normalize_for_match(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[\"'`\u2018\u2019\u201c\u201d]", "", text)
    return re.sub(r"\s+", " ", text).strip()


_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def quote_match_ratio(quote: str, source: str) -> float:
    """How well ``quote`` appears verbatim inside ``source`` (0..1).

    Used to confirm that evidence quoted by the verifier LLM actually exists in
    the retrieved chunk — a guard against fabricated evidence. Token-level
    alignment tolerates minor formatting differences, but any number in the
    quote that is absent from the source makes the quote invalid (score 0).
    """
    q = normalize_for_match(quote).rstrip(".")
    s = normalize_for_match(source)
    if not q:
        return 0.0
    if q in s:
        return 1.0
    if set(_NUM.findall(q)) - set(_NUM.findall(s)):
        return 0.0
    q_tokens, s_tokens = tokenize(q), tokenize(s)
    if not q_tokens:
        return 0.0
    matcher = SequenceMatcher(None, s_tokens, q_tokens, autojunk=False)
    matched = sum(b.size for b in matcher.get_matching_blocks() if b.size >= 2)
    return matched / len(q_tokens)


def token_f1(prediction: str, reference: str) -> float:
    pred, ref = tokenize(prediction), tokenize(reference)
    if not pred or not ref:
        return 0.0
    ref_counts: dict[str, int] = {}
    for t in ref:
        ref_counts[t] = ref_counts.get(t, 0) + 1
    common = 0
    for t in pred:
        if ref_counts.get(t, 0) > 0:
            common += 1
            ref_counts[t] -= 1
    if common == 0:
        return 0.0
    precision, recall = common / len(pred), common / len(ref)
    return 2 * precision * recall / (precision + recall)


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKC", name).replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .")
    return name[:200] or "upload"
