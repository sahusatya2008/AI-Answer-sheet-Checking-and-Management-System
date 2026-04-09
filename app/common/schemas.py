from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field


UserRole = Literal["admin", "teacher", "student", "reviewer"]
QuestionType = Literal["subjective", "numerical"]


class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole


class UserLogin(BaseModel):
    email: str
    password: str


class UserPublic(BaseModel):
    id: int
    full_name: str
    email: str
    role: UserRole
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class ExamCreate(BaseModel):
    title: str
    subject: str
    description: str = ""


class ExamPublic(BaseModel):
    id: int
    title: str
    subject: str
    description: str
    teacher_id: int
    created_at: datetime


class MarkingStep(BaseModel):
    label: str
    points: float
    expected_evidence: str = ""


class MarkingScheme(BaseModel):
    strictness: Literal["lenient", "balanced", "strict"] = "balanced"
    partial_credit: bool = True
    concept_weight: float = 0.35
    semantic_weight: float = 0.35
    clarity_weight: float = 0.15
    logic_weight: float = 0.15
    step_rules: List[MarkingStep] = Field(default_factory=list)


class QuestionCreate(BaseModel):
    exam_id: int
    prompt: str
    question_type: QuestionType = "subjective"
    max_marks: float = 5.0
    model_answer: str
    expected_concepts: List[str] = Field(default_factory=list)
    marking_scheme: MarkingScheme = Field(default_factory=MarkingScheme)


class QuestionPublic(BaseModel):
    id: int
    exam_id: int
    prompt: str
    question_type: QuestionType
    max_marks: float
    model_answer: str
    expected_concepts: List[str]
    marking_scheme: MarkingScheme
    strictness: str
    created_at: datetime


class SubmissionCreate(BaseModel):
    question_id: int
    answer_text: str = ""


class SubmissionPublic(BaseModel):
    id: int
    question_id: int
    student_id: int
    answer_text: str
    file_path: str
    extracted_text: str
    status: str
    marks_awarded: float
    confidence: float
    feedback_summary: str
    requires_human_review: bool
    created_at: datetime
    updated_at: datetime


class OCRRequest(BaseModel):
    submission_id: int
    answer_text: str = ""
    file_path: str = ""


class OCRResponse(BaseModel):
    extracted_text: str
    confidence: float
    provider_chain: List[str]
    retry_recommended: bool = False
    requires_human_review: bool = False


class SemanticRequest(BaseModel):
    question_prompt: str
    model_answer: str
    student_answer: str
    expected_concepts: List[str] = Field(default_factory=list)


class SemanticResponse(BaseModel):
    semantic_similarity: float
    concept_coverage: float
    matched_concepts: List[str]
    missing_concepts: List[str]
    extracted_concepts: List[str]
    paraphrase_likelihood: float
    clarity_score: float
    logical_structure_score: float


class StepScore(BaseModel):
    label: str
    awarded: float
    max_points: float
    evidence: str
    confidence: float
    reasoning: str


class EvaluationRequest(BaseModel):
    question_type: QuestionType
    max_marks: float
    marking_scheme: MarkingScheme
    model_answer: str
    student_answer: str
    semantic: SemanticResponse


class ModelValidation(BaseModel):
    model: str
    raw_score: float
    confidence: float
    reasoning: List[str]


class EvaluationResponse(BaseModel):
    total_score: float
    max_marks: float
    confidence: float
    reasoning: List[str]
    rubric_breakdown: Dict[str, float]
    step_breakdown: List[StepScore]
    model_validations: List[ModelValidation]
    arbitration_triggered: bool
    requires_human_review: bool


class FeedbackRequest(BaseModel):
    question_prompt: str
    model_answer: str
    student_answer: str
    semantic: SemanticResponse
    evaluation: EvaluationResponse


class FeedbackResponse(BaseModel):
    summary: str
    mistakes: List[str]
    correct_method: List[str]
    suggestions: List[str]


class PlagiarismRequest(BaseModel):
    submission_id: int
    question_id: int
    student_answer: str


class PlagiarismMatchResponse(BaseModel):
    matched_submission_id: Optional[int]
    similarity: float
    source_label: str


class PlagiarismResponse(BaseModel):
    flagged: bool
    matches: List[PlagiarismMatchResponse]


class AuditRequest(BaseModel):
    submission_id: int
    stage_payloads: Dict[str, dict]


class AuditResponse(BaseModel):
    stored_stages: List[str]
    audit_path: str


class IngestionRequest(BaseModel):
    submission_id: int


class IngestionResponse(BaseModel):
    submission_id: int
    status: str
    extracted_text: str
    evaluation: EvaluationResponse
    feedback: FeedbackResponse
    plagiarism: PlagiarismResponse
    audit: AuditResponse
