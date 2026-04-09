from __future__ import annotations

import math
import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Iterable, List, Sequence, Set, Tuple


STOP_WORDS: Set[str] = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "has",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "was",
    "were",
    "with",
    "this",
    "these",
    "those",
    "their",
    "there",
    "into",
    "your",
    "they",
    "them",
}


WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def tokenize(text: str) -> List[str]:
    return [token.lower() for token in WORD_RE.findall(text)]


def content_tokens(text: str) -> List[str]:
    return [token for token in tokenize(text) if token not in STOP_WORDS and len(token) > 2]


def split_sentences(text: str) -> List[str]:
    items = [chunk.strip() for chunk in SENTENCE_RE.split(text) if chunk.strip()]
    return items if items else ([text.strip()] if text.strip() else [])


def split_steps(text: str) -> List[str]:
    segments = []
    for block in text.splitlines():
        cleaned = block.strip()
        if not cleaned:
            continue
        if re.match(r"^(\d+[\).:-]|step\s+\d+)", cleaned.lower()):
            segments.append(cleaned)
            continue
        if "=" in cleaned or "->" in cleaned:
            segments.append(cleaned)
            continue
        segments.extend(split_sentences(cleaned))
    return segments if segments else split_sentences(text)


def jaccard_similarity(a: Iterable[str], b: Iterable[str]) -> float:
    left = set(a)
    right = set(b)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def cosine_similarity_from_tokens(a: Sequence[str], b: Sequence[str]) -> float:
    left = Counter(a)
    right = Counter(b)
    if not left or not right:
        return 0.0
    common = set(left) & set(right)
    numerator = sum(left[token] * right[token] for token in common)
    left_mag = math.sqrt(sum(value * value for value in left.values()))
    right_mag = math.sqrt(sum(value * value for value in right.values()))
    if not left_mag or not right_mag:
        return 0.0
    return numerator / (left_mag * right_mag)


def semantic_similarity(a: str, b: str) -> float:
    normalized_a = normalize_text(a)
    normalized_b = normalize_text(b)
    lexical = SequenceMatcher(None, normalized_a, normalized_b).ratio()
    content_a = content_tokens(a)
    content_b = content_tokens(b)
    token_cosine = cosine_similarity_from_tokens(content_a, content_b)
    jaccard = jaccard_similarity(content_a, content_b)
    return round((lexical * 0.2) + (token_cosine * 0.45) + (jaccard * 0.35), 4)


def extract_concepts(text: str, limit: int = 12) -> List[str]:
    counts = Counter(content_tokens(text))
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    return [token for token, _ in ranked[:limit]]


def coverage(expected: Sequence[str], actual: Sequence[str]) -> Tuple[float, List[str], List[str]]:
    expected_set = set(expected)
    actual_set = set(actual)
    if not expected_set:
        return 1.0, [], sorted(actual_set)
    matched = sorted(expected_set & actual_set)
    missing = sorted(expected_set - actual_set)
    return round(len(matched) / len(expected_set), 4), matched, missing


def clarity_score(text: str) -> float:
    sentences = split_sentences(text)
    if not sentences:
        return 0.0
    avg_length = sum(len(tokenize(sentence)) for sentence in sentences) / len(sentences)
    punctuation_bonus = 0.1 if re.search(r"[,:;]", text) else 0.0
    line_bonus = 0.1 if len(text.splitlines()) > 1 else 0.0
    score = 0.45
    if 6 <= avg_length <= 24:
        score += 0.25
    elif avg_length < 40:
        score += 0.18
    else:
        score += 0.1
    score += punctuation_bonus + line_bonus
    return round(min(score, 1.0), 4)


def logical_structure_score(text: str) -> float:
    steps = split_steps(text)
    if not steps:
        return 0.0
    connectors = re.findall(r"\b(first|next|then|therefore|thus|finally|because|hence)\b", normalize_text(text))
    numbering_bonus = 0.2 if any(re.match(r"^(\d+[\).:-]|step\s+\d+)", step.lower()) for step in steps) else 0.0
    equality_bonus = 0.15 if text.count("=") >= 1 else 0.0
    connector_bonus = min(len(connectors) * 0.08, 0.24)
    raw = 0.35 + numbering_bonus + equality_bonus + connector_bonus + min(len(steps) * 0.04, 0.2)
    return round(min(raw, 1.0), 4)
