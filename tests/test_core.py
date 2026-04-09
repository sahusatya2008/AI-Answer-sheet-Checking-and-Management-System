import unittest

from app.common.ai import (
    analyze_semantics,
    build_question_analysis,
    detect_plagiarism,
    evaluate_answer,
)
from app.common.domain import AnswerType, EvaluationRequest, FeedbackResponse, MarkingScheme, SemanticResponse
from app.common.exam_workflow import split_answers_by_question
from app.common.security import create_access_token, decode_access_token, hash_password, verify_password


class SecurityTests(unittest.TestCase):
    def test_password_hash_roundtrip(self):
        hashed = hash_password("StrongPassword!9")
        self.assertTrue(verify_password("StrongPassword!9", hashed))
        self.assertFalse(verify_password("wrong", hashed))

    def test_jwt_roundtrip(self):
        token = create_access_token("42", "student")
        payload = decode_access_token(token)
        self.assertEqual(payload["sub"], "42")
        self.assertEqual(payload["role"], "student")


class EvaluationTests(unittest.TestCase):
    def test_subjective_answer_scores_reasonably(self):
        semantic = analyze_semantics(
            "Explain evaporation in the water cycle.",
            "Evaporation changes liquid water into vapor and starts the water cycle.",
            "Evaporation turns liquid water into water vapor, which rises and begins the cycle.",
        )
        response = evaluate_answer(
            EvaluationRequest(
                answer_type=AnswerType.SUBJECTIVE,
                question_text="Explain evaporation in the water cycle.",
                model_answer="Evaporation changes liquid water into vapor and starts the water cycle.",
                student_answer="Evaporation turns liquid water into water vapor, which rises and begins the cycle.",
                scheme=MarkingScheme(max_marks=10.0),
                semantic_analysis=semantic,
            )
        )
        self.assertGreaterEqual(response.score, 6.0)
        self.assertGreater(response.confidence, 0.5)

    def test_question_splitter_handles_q_ans_format(self):
        questions = [
            {"id": 11, "question_number": "Q1"},
            {"id": 12, "question_number": "Q2"},
        ]
        text = "Q1-Ans Evaporation changes water into vapor.\nQ2-Ans Condensation turns vapor into droplets."
        result = split_answers_by_question(text, questions)
        self.assertIn("Evaporation", result[11])
        self.assertIn("Condensation", result[12])

    def test_numerical_answer_creates_step_breakdown(self):
        semantic = SemanticResponse(
            semantic_similarity=0.8,
            concept_coverage=0.7,
            missing_concepts=[],
            detected_concepts=["formula", "calculation"],
            paraphrase_match=True,
            clarity_score=0.8,
            structure_score=0.8,
        )
        response = evaluate_answer(
            EvaluationRequest(
                answer_type=AnswerType.NUMERICAL,
                question_text="Solve 2 + 2",
                model_answer="2 + 2 = 4",
                student_answer="2 + 2 = 4\nFinal answer = 4",
                scheme=MarkingScheme(max_marks=5.0),
                semantic_analysis=semantic,
            )
        )
        self.assertTrue(response.breakdown.step_breakdown)
        self.assertGreater(response.score, 0.0)

    def test_question_analysis_returns_human_readable_sections(self):
        semantic = analyze_semantics(
            "Explain evaporation in the water cycle.",
            "Evaporation changes liquid water into vapor and starts the water cycle.",
            "Evaporation changes water into vapor and starts the cycle.",
        )
        evaluation = evaluate_answer(
            EvaluationRequest(
                answer_type=AnswerType.SUBJECTIVE,
                question_text="Explain evaporation in the water cycle.",
                model_answer="Evaporation changes liquid water into vapor and starts the water cycle.",
                student_answer="Evaporation changes water into vapor and starts the cycle.",
                scheme=MarkingScheme(max_marks=10.0),
                semantic_analysis=semantic,
            )
        )
        analysis = build_question_analysis(
            question_text="Explain evaporation in the water cycle.",
            model_answer="Evaporation changes liquid water into vapor and starts the water cycle.",
            student_answer="Evaporation changes water into vapor and starts the cycle.",
            evaluation=evaluation,
            semantic=semantic,
            feedback=FeedbackResponse(
                mistakes=["Missed one minor supporting detail."],
                correct_method="Evaporation changes liquid water into vapor and starts the water cycle.",
                improvement_suggestions=["Add one more supporting line."],
                positive_notes=["Strong relevance."],
            ),
            answer_type=AnswerType.SUBJECTIVE,
            checking_notes="Reward explanation quality.",
            ocr_confidence=0.9,
        )
        self.assertIn("awarded_mark_reasons", analysis)
        self.assertIn("what_more_can_be_written", analysis)
        self.assertTrue(analysis["teacher_summary"])


class PlagiarismTests(unittest.TestCase):
    def test_plagiarism_risk_detects_close_match(self):
        result = detect_plagiarism(
            "Photosynthesis converts light energy into chemical energy in plants.",
            "Photosynthesis converts light energy into chemical energy in plants.",
            ["Plants convert light energy into chemical energy through photosynthesis."],
        )
        self.assertIn(result.risk_level, {"medium", "high"})


if __name__ == "__main__":
    unittest.main()
