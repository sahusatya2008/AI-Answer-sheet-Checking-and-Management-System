from __future__ import annotations

from app.common.schemas import MarkingScheme


STRICTNESS_ADJUSTMENTS = {
    "lenient": 0.06,
    "balanced": 0.0,
    "strict": -0.06,
}


def strictness_adjustment(strictness: str) -> float:
    return STRICTNESS_ADJUSTMENTS.get(strictness, 0.0)


def normalize_marking_scheme(marking_scheme: MarkingScheme) -> MarkingScheme:
    total_weight = (
        marking_scheme.semantic_weight
        + marking_scheme.concept_weight
        + marking_scheme.clarity_weight
        + marking_scheme.logic_weight
    )
    if total_weight <= 0:
        return MarkingScheme()
    if abs(total_weight - 1.0) < 0.0001:
        return marking_scheme
    return MarkingScheme(
        strictness=marking_scheme.strictness,
        partial_credit=marking_scheme.partial_credit,
        concept_weight=marking_scheme.concept_weight / total_weight,
        semantic_weight=marking_scheme.semantic_weight / total_weight,
        clarity_weight=marking_scheme.clarity_weight / total_weight,
        logic_weight=marking_scheme.logic_weight / total_weight,
        step_rules=marking_scheme.step_rules,
    )
