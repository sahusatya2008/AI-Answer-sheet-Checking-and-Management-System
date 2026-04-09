from __future__ import annotations

import math
import re
from typing import List, Optional, Tuple

from app.common.marking_logic import normalize_marking_scheme, strictness_adjustment
from app.common.schemas import EvaluationRequest, EvaluationResponse, ModelValidation, StepScore
from app.common.text_utils import semantic_similarity, split_steps


def _segment_match(expected: str, student_segments: List[str]) -> Tuple[str, float]:
    if not student_segments:
        return "", 0.0
    scored = [(segment, semantic_similarity(expected, segment)) for segment in student_segments]
    best_segment, score = max(scored, key=lambda item: item[1])
    return best_segment, score


def _line_numeric_value(text: str) -> Optional[float]:
    matches = re.findall(r"-?\d+(?:\.\d+)?", text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def _numeric_similarity(expected: str, actual: str) -> float:
    expected_value = _line_numeric_value(expected)
    actual_value = _line_numeric_value(actual)
    if expected_value is None or actual_value is None:
        return semantic_similarity(expected, actual)
    if expected_value == actual_value:
        return 1.0
    denominator = max(abs(expected_value), 1.0)
    distance = abs(expected_value - actual_value) / denominator
    return round(max(0.0, 1.0 - distance), 4)


def _classify_numeric_step(text: str, is_last: bool) -> str:
    lowered = text.lower()
    has_letters = bool(re.search(r"[a-z]", lowered))
    has_numbers = bool(re.search(r"\d", lowered))
    has_equals = "=" in lowered
    if "answer" in lowered or "therefore" in lowered or is_last:
        return "final result"
    if has_letters and has_equals and not has_numbers:
        return "formula"
    if has_letters and has_numbers and has_equals:
        return "substitution"
    if has_numbers and has_equals:
        return "calculation"
    return "reasoning"


def _evaluate_subjective_steps(request: EvaluationRequest) -> List[StepScore]:
    student_segments = split_steps(request.student_answer)
    scheme = normalize_marking_scheme(request.marking_scheme)
    if not scheme.step_rules:
        return []

    steps: List[StepScore] = []
    for rule in scheme.step_rules:
        prompt = f"{rule.label}. {rule.expected_evidence or request.model_answer}"
        evidence, similarity = _segment_match(prompt, student_segments)
        awarded = round(rule.points * similarity, 2) if scheme.partial_credit else (rule.points if similarity >= 0.75 else 0.0)
        steps.append(
            StepScore(
                label=rule.label,
                awarded=min(awarded, rule.points),
                max_points=rule.points,
                evidence=evidence,
                confidence=round(similarity, 4),
                reasoning=(
                    f"Matched against the strongest student segment with {similarity:.0%} semantic alignment."
                    if evidence
                    else "No supporting evidence found in the answer."
                ),
            )
        )
    return steps


def _evaluate_numeric_steps(request: EvaluationRequest) -> List[StepScore]:
    student_segments = split_steps(request.student_answer)
    model_segments = split_steps(request.model_answer)
    scheme = normalize_marking_scheme(request.marking_scheme)

    if scheme.step_rules:
        results: List[StepScore] = []
        for index, rule in enumerate(scheme.step_rules):
            expected = rule.expected_evidence or (model_segments[index] if index < len(model_segments) else rule.label)
            evidence, score = _segment_match(expected, student_segments)
            if evidence:
                score = max(score, _numeric_similarity(expected, evidence))
            awarded = round(rule.points * score, 2) if scheme.partial_credit else (rule.points if score >= 0.8 else 0.0)
            results.append(
                StepScore(
                    label=rule.label,
                    awarded=min(awarded, rule.points),
                    max_points=rule.points,
                    evidence=evidence,
                    confidence=round(score, 4),
                    reasoning="Score derived from mathematical step similarity and final numeric agreement." if evidence else "Expected step not located.",
                )
            )
        return results

    if not student_segments:
        student_segments = [request.student_answer]
    default_rules = [("formula", 0.25), ("substitution", 0.25), ("calculation", 0.25), ("final result", 0.25)]
    results = []
    for label, weight in default_rules:
        candidates = [
            segment for idx, segment in enumerate(student_segments) if _classify_numeric_step(segment, idx == len(student_segments) - 1) == label
        ]
        evidence = candidates[0] if candidates else ""
        reference = next(
            (
                segment
                for idx, segment in enumerate(model_segments)
                if _classify_numeric_step(segment, idx == len(model_segments) - 1) == label
            ),
            label,
        )
        score = _numeric_similarity(reference, evidence) if evidence else 0.0
        max_points = round(request.max_marks * weight, 2)
        results.append(
            StepScore(
                label=label.title(),
                awarded=round(max_points * score, 2),
                max_points=max_points,
                evidence=evidence,
                confidence=round(score, 4),
                reasoning="Derived from automatic step classification and numeric consistency.",
            )
        )
    return results


def evaluate_answer(request: EvaluationRequest) -> EvaluationResponse:
    scheme = normalize_marking_scheme(request.marking_scheme)
    strictness_delta = strictness_adjustment(scheme.strictness)
    semantic = request.semantic

    rubric = {
        "correctness": round(semantic.semantic_similarity + strictness_delta, 4),
        "completeness": round(semantic.concept_coverage + strictness_delta, 4),
        "clarity": semantic.clarity_score,
        "logical_structure": semantic.logical_structure_score,
    }
    rubric = {key: min(max(value, 0.0), 1.0) for key, value in rubric.items()}

    model_a = (
        rubric["correctness"] * scheme.semantic_weight
        + rubric["completeness"] * scheme.concept_weight
        + rubric["clarity"] * scheme.clarity_weight
        + rubric["logical_structure"] * scheme.logic_weight
    )
    model_b = (
        rubric["correctness"] * 0.25
        + rubric["completeness"] * 0.4
        + rubric["clarity"] * 0.15
        + rubric["logical_structure"] * 0.2
    )

    if request.question_type == "numerical":
        step_breakdown = _evaluate_numeric_steps(request)
        step_ratio = sum(step.awarded for step in step_breakdown) / max(sum(step.max_points for step in step_breakdown), 1.0)
        model_a = (model_a * 0.45) + (step_ratio * 0.55)
        model_b = (model_b * 0.35) + (step_ratio * 0.65)
    else:
        step_breakdown = _evaluate_subjective_steps(request)
        if step_breakdown:
            step_ratio = sum(step.awarded for step in step_breakdown) / max(sum(step.max_points for step in step_breakdown), 1.0)
            model_a = (model_a * 0.85) + (step_ratio * 0.15)
            model_b = (model_b * 0.85) + (step_ratio * 0.15)

    arbitration_triggered = abs(model_a - model_b) > 0.12
    confidence = round(
        min(
            1.0,
            (
                0.35 * semantic.semantic_similarity
                + 0.25 * semantic.concept_coverage
                + 0.15 * semantic.clarity_score
                + 0.15 * semantic.logical_structure_score
                + 0.10 * (1.0 - abs(model_a - model_b))
            ),
        ),
        4,
    )
    normalized = round((model_a + model_b) / 2, 4)
    if arbitration_triggered:
        normalized = round((normalized * 0.65) + (max(model_a, model_b) * 0.2) + (min(model_a, model_b) * 0.15), 4)

    score = round(max(0.0, min(request.max_marks, normalized * request.max_marks)), 2)
    reasoning = [
        f"Semantic alignment measured at {semantic.semantic_similarity:.0%}.",
        f"Concept coverage reached {semantic.concept_coverage:.0%} with missing concepts: {', '.join(semantic.missing_concepts) or 'none'}.",
        f"Clarity score is {semantic.clarity_score:.0%} and logical structure score is {semantic.logical_structure_score:.0%}.",
    ]
    if arbitration_triggered:
        reasoning.append("Dual-model validation disagreed beyond tolerance, so arbitration blended both outcomes.")
    if step_breakdown:
        reasoning.append(f"Step-level evaluation considered {len(step_breakdown)} rubric step(s).")

    validations = [
        ModelValidation(
            model="model_a_semantic_primary",
            raw_score=round(model_a * request.max_marks, 2),
            confidence=round(min(1.0, confidence + 0.03), 4),
            reasoning=[
                "Primary scorer emphasizes semantic match and rubric balance.",
                f"Normalized score before scaling: {model_a:.2f}.",
            ],
        ),
        ModelValidation(
            model="model_b_cross_check",
            raw_score=round(model_b * request.max_marks, 2),
            confidence=round(max(0.0, confidence - 0.02), 4),
            reasoning=[
                "Cross-check scorer emphasizes concept completeness and structure.",
                f"Normalized score before scaling: {model_b:.2f}.",
            ],
        ),
    ]

    return EvaluationResponse(
        total_score=score,
        max_marks=request.max_marks,
        confidence=confidence,
        reasoning=reasoning,
        rubric_breakdown=rubric,
        step_breakdown=step_breakdown,
        model_validations=validations,
        arbitration_triggered=arbitration_triggered,
        requires_human_review=confidence < 0.7 or arbitration_triggered,
    )
