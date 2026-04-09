from __future__ import annotations

from typing import Iterable, List

from app.common.schemas import SemanticRequest, SemanticResponse
from app.common.text_utils import (
    clarity_score,
    content_tokens,
    coverage,
    extract_concepts,
    logical_structure_score,
    semantic_similarity,
)


def _candidate_answers(model_answer: str) -> List[str]:
    splitters = ["\n---\n", "||", "\nOR\n", "\nor\n"]
    answers = [model_answer]
    for splitter in splitters:
        if splitter in model_answer:
            answers = [item.strip() for item in model_answer.split(splitter) if item.strip()]
            break
    return answers


def analyze_semantics(request: SemanticRequest) -> SemanticResponse:
    candidates = _candidate_answers(request.model_answer)
    best_answer = max(candidates, key=lambda candidate: semantic_similarity(candidate, request.student_answer))
    extracted = extract_concepts(request.student_answer)
    expected = request.expected_concepts or extract_concepts(best_answer)
    coverage_score, matched, missing = coverage(expected, extracted)
    similarity = semantic_similarity(best_answer, request.student_answer)

    model_tokens = set(content_tokens(best_answer))
    student_tokens = set(content_tokens(request.student_answer))
    paraphrase_likelihood = round(
        min(1.0, (similarity * 0.65) + (len((student_tokens - model_tokens)) / max(len(student_tokens), 1) * 0.35)),
        4,
    )

    return SemanticResponse(
        semantic_similarity=similarity,
        concept_coverage=coverage_score,
        matched_concepts=matched,
        missing_concepts=missing,
        extracted_concepts=extracted,
        paraphrase_likelihood=paraphrase_likelihood,
        clarity_score=clarity_score(request.student_answer),
        logical_structure_score=logical_structure_score(request.student_answer),
    )
