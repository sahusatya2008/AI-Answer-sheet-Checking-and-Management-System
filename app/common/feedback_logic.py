from __future__ import annotations

from app.common.schemas import FeedbackRequest, FeedbackResponse
from app.common.text_utils import split_sentences


def generate_feedback(request: FeedbackRequest) -> FeedbackResponse:
    evaluation = request.evaluation
    semantic = request.semantic
    percentage = (evaluation.total_score / max(evaluation.max_marks, 1.0)) * 100

    if percentage >= 85:
        summary = "Strong answer with clear understanding and good conceptual coverage."
    elif percentage >= 65:
        summary = "Good attempt, but a few ideas or steps need stronger support."
    elif percentage >= 45:
        summary = "Partially correct answer with noticeable gaps in explanation or execution."
    else:
        summary = "The answer needs significant improvement in both accuracy and completeness."

    mistakes = []
    if semantic.missing_concepts:
        mistakes.append(f"Missing core concepts: {', '.join(semantic.missing_concepts[:5])}.")
    if semantic.clarity_score < 0.6:
        mistakes.append("Explanation clarity is weak; the answer would benefit from shorter, more explicit statements.")
    if semantic.logical_structure_score < 0.6:
        mistakes.append("Logical flow is hard to follow; present the reasoning in a step-by-step sequence.")
    for step in evaluation.step_breakdown:
        if step.awarded < step.max_points * 0.55:
            mistakes.append(f"The step '{step.label}' was not fully justified.")

    model_sentences = split_sentences(request.model_answer)
    correct_method = model_sentences[:3] if model_sentences else [request.model_answer]

    suggestions = []
    if semantic.concept_coverage < 0.75:
        suggestions.append("Cover all expected concepts before concluding the answer.")
    if evaluation.step_breakdown:
        suggestions.append("Show each calculation or reasoning step explicitly to earn partial credit reliably.")
    suggestions.append("Use the model formula or principle early, then explain how each variable affects the result.")
    if request.semantic.paraphrase_likelihood > 0.7:
        suggestions.append("Your wording is acceptable; focus next on precision and completeness rather than memorization.")

    return FeedbackResponse(
        summary=summary,
        mistakes=mistakes[:5],
        correct_method=correct_method[:4],
        suggestions=suggestions[:5],
    )
