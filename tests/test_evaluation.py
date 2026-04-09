from app.common.evaluation_logic import evaluate_answer
from app.common.schemas import EvaluationRequest, MarkingScheme, SemanticResponse


def test_subjective_answer_receives_high_score_for_strong_alignment() -> None:
    request = EvaluationRequest(
        question_type="subjective",
        max_marks=10.0,
        marking_scheme=MarkingScheme(
            strictness="balanced",
            step_rules=[
                {"label": "Defines Ohm's law", "points": 4, "expected_evidence": "current proportional to voltage"},
                {"label": "Shows formula", "points": 3, "expected_evidence": "V = I R"},
                {"label": "Explains resistance effect", "points": 3, "expected_evidence": "current decreases when resistance increases"},
            ],
        ),
        model_answer="Ohm's law states that V = I R and current increases with voltage while decreasing with resistance.",
        student_answer="Ohm's law says voltage equals current into resistance. If voltage rises current rises, and more resistance reduces current.",
        semantic=SemanticResponse(
            semantic_similarity=0.9,
            concept_coverage=0.85,
            matched_concepts=["ohm", "voltage", "current", "resistance"],
            missing_concepts=[],
            extracted_concepts=["ohm", "voltage", "current", "resistance"],
            paraphrase_likelihood=0.82,
            clarity_score=0.78,
            logical_structure_score=0.75,
        ),
    )
    result = evaluate_answer(request)
    assert result.total_score >= 7.5
    assert result.confidence >= 0.7
    assert result.step_breakdown


def test_numerical_answer_rewards_stepwise_work() -> None:
    request = EvaluationRequest(
        question_type="numerical",
        max_marks=8.0,
        marking_scheme=MarkingScheme(
            strictness="balanced",
            step_rules=[
                {"label": "Formula", "points": 2, "expected_evidence": "V = I R"},
                {"label": "Substitution", "points": 2, "expected_evidence": "V = 2 x 5"},
                {"label": "Calculation", "points": 2, "expected_evidence": "V = 10"},
                {"label": "Final result", "points": 2, "expected_evidence": "Answer = 10 V"},
            ],
        ),
        model_answer="V = I R\nV = 2 x 5\nV = 10\nAnswer = 10 V",
        student_answer="V = I R\nV = 2 x 5\nV = 10\nAnswer = 10 V",
        semantic=SemanticResponse(
            semantic_similarity=0.88,
            concept_coverage=0.88,
            matched_concepts=["v", "i", "r"],
            missing_concepts=[],
            extracted_concepts=["v", "i", "r"],
            paraphrase_likelihood=0.65,
            clarity_score=0.9,
            logical_structure_score=0.92,
        ),
    )
    result = evaluate_answer(request)
    assert result.total_score >= 7.0
    assert len(result.step_breakdown) == 4
