from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Role(str, Enum):
    ADMIN = "admin"
    TEACHER = "teacher"
    STUDENT = "student"
    REVIEWER = "reviewer"


class AnswerType(str, Enum):
    SUBJECTIVE = "subjective"
    NUMERICAL = "numerical"


class StrictnessLevel(str, Enum):
    LENIENT = "lenient"
    BALANCED = "balanced"
    STRICT = "strict"


class UserCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str
    password: str = Field(min_length=8, max_length=128)
    role: Role


class LoginRequest(BaseModel):
    email: str
    password: str


class UserPublic(BaseModel):
    id: int
    name: str
    email: str
    role: Role


class ExamCreate(BaseModel):
    title: str
    subject: str
    strictness: StrictnessLevel = StrictnessLevel.BALANCED


class ExamPublic(BaseModel):
    id: int
    title: str
    subject: str
    strictness: StrictnessLevel
    teacher_id: int


class QuestionCreate(BaseModel):
    exam_id: int
    prompt: str
    model_answer: str
    answer_type: AnswerType = AnswerType.SUBJECTIVE
    max_marks: float = 10.0


class QuestionPublic(BaseModel):
    id: int
    exam_id: int
    prompt: str
    model_answer: str
    answer_type: AnswerType
    max_marks: float


class MarkingStep(BaseModel):
    name: str
    marks: float
    description: str


class MarkingScheme(BaseModel):
    question_id: Optional[int] = None
    strictness: StrictnessLevel = StrictnessLevel.BALANCED
    partial_marking: bool = True
    max_marks: float = 10.0
    steps: List[MarkingStep] = Field(default_factory=list)
    rubric_weights: Dict[str, float] = Field(
        default_factory=lambda: {
            "correctness": 0.4,
            "completeness": 0.3,
            "clarity": 0.15,
            "logical_structure": 0.15,
        }
    )


class SubmissionCreate(BaseModel):
    question_id: int
    answer_text: Optional[str] = None
    source_type: str = "typed"


class OcrRequest(BaseModel):
    source_type: str
    raw_text: Optional[str] = None
    file_path: Optional[str] = None


class OcrResponse(BaseModel):
    extracted_text: str
    confidence: float
    provider: str
    math_symbols_detected: List[str] = Field(default_factory=list)
    needs_human_review: bool = False


class SemanticRequest(BaseModel):
    question_text: str
    model_answer: str
    student_answer: str


class SemanticResponse(BaseModel):
    semantic_similarity: float
    concept_coverage: float
    missing_concepts: List[str]
    detected_concepts: List[str]
    paraphrase_match: bool
    clarity_score: float
    structure_score: float


class EvaluationRequest(BaseModel):
    answer_type: AnswerType
    question_text: str
    model_answer: str
    student_answer: str
    scheme: MarkingScheme
    semantic_analysis: SemanticResponse


class EvaluationBreakdown(BaseModel):
    correctness: float
    completeness: float
    clarity: float
    logical_structure: float
    step_breakdown: List[Dict[str, Any]] = Field(default_factory=list)


class EvaluationResponse(BaseModel):
    score: float
    max_score: float
    confidence: float
    needs_human_review: bool
    arbitration_used: bool
    summary: str
    breakdown: EvaluationBreakdown
    rationales: List[str]


class FeedbackRequest(BaseModel):
    question_text: str
    model_answer: str
    student_answer: str
    evaluation: EvaluationResponse
    semantic_analysis: SemanticResponse


class FeedbackResponse(BaseModel):
    mistakes: List[str]
    correct_method: str
    improvement_suggestions: List[str]
    positive_notes: List[str]


class PlagiarismRequest(BaseModel):
    question_id: int
    student_answer: str
    model_answer: str
    peer_answers: List[str] = Field(default_factory=list)


class PlagiarismResponse(BaseModel):
    peer_similarity_max: float
    copied_from_model_answer: bool
    risk_level: str
    matched_samples: List[str]


class AuditRequest(BaseModel):
    submission_id: int
    original_answer: str
    extracted_text: str
    evaluation: EvaluationResponse
    feedback: FeedbackResponse
    plagiarism: PlagiarismResponse
    confidence: float


class PipelineRequest(BaseModel):
    submission_id: int
    question_text: str
    model_answer: str
    student_answer: str
    answer_type: AnswerType
    scheme: MarkingScheme
    source_type: str = "typed"
    file_path: Optional[str] = None
    peer_answers: List[str] = Field(default_factory=list)


class PipelineResponse(BaseModel):
    extracted_text: str
    ocr: OcrResponse
    semantic_analysis: SemanticResponse
    evaluation: EvaluationResponse
    feedback: FeedbackResponse
    plagiarism: PlagiarismResponse
    audit_log_path: str
