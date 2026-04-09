from __future__ import annotations

import ast
import math
import re
from difflib import SequenceMatcher
from statistics import mean
from typing import Dict, Iterable, List, Optional, Tuple

from app.common.config import settings
from app.common.domain import (
    AnswerType,
    EvaluationBreakdown,
    EvaluationRequest,
    EvaluationResponse,
    FeedbackResponse,
    OcrResponse,
    PlagiarismResponse,
    SemanticResponse,
)
from app.common.storage import storage


STOPWORDS = {
    "the",
    "is",
    "are",
    "was",
    "were",
    "and",
    "with",
    "that",
    "this",
    "from",
    "into",
    "because",
    "have",
    "has",
    "had",
    "for",
    "you",
    "your",
    "their",
    "there",
    "they",
    "them",
    "then",
    "than",
    "when",
    "where",
    "which",
    "what",
    "about",
    "after",
    "before",
}

QUESTION_GENERIC_TERMS = {
    "explain",
    "describe",
    "state",
    "answer",
    "question",
    "write",
    "discuss",
    "mention",
    "briefly",
    "short",
    "note",
    "give",
    "list",
    "define",
    "calculate",
    "derive",
    "compare",
    "differentiate",
    "justify",
    "show",
    "prove",
    "what",
    "why",
    "how",
}

PHRASE_NORMALIZATION = {
    "water vapor": "vapor",
    "liquid water": "water",
    "q l": "q1",
    "q i": "q1",
    "ans :": "ans:",
    "answer :": "answer:",
}

TOKEN_NORMALIZATION = {
    "turns": "changes",
    "begins": "starts",
    "begin": "start",
    "initiates": "starts",
    "vapour": "vapor",
    "rises": "moves",
    "organise": "organize",
    "colour": "color",
}

OCR_NORMALIZATION = {
    "0f": "of",
    "lnto": "into",
    " becausc ": " because ",
    " condcnsation ": " condensation ",
    " prccipitation ": " precipitation ",
}


def normalize_text(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    for original, replacement in PHRASE_NORMALIZATION.items():
        normalized = normalized.replace(original, replacement)
    return normalized


def repair_ocr_artifacts(text: str) -> str:
    cleaned = text.replace("\r", "\n")
    for original, replacement in OCR_NORMALIZATION.items():
        cleaned = cleaned.replace(original, replacement)
    cleaned = re.sub(r"(?im)^\s*q\s*([0-9]+)\s*[\-|.)]?\s*ans", r"Q\1 Ans", cleaned)
    cleaned = re.sub(r"(?im)^\s*question\s*([0-9]+)\s*[\-|.)]?", r"Q\1 ", cleaned)
    cleaned = re.sub(r"(?im)^\s*([0-9]+)\s*[\-|.)]\s*ans", r"Q\1 Ans", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def tokenize(text: str) -> List[str]:
    tokens = []
    for token in re.findall(r"[a-zA-Z0-9]+", normalize_text(text)):
        canonical = TOKEN_NORMALIZATION.get(token, token)
        if canonical not in STOPWORDS:
            tokens.append(canonical)
    return tokens


def extract_concepts(text: str) -> List[str]:
    tokens = tokenize(text)
    singletons = [token for token in tokens if len(token) > 3]
    bigrams = [" ".join(tokens[index : index + 2]) for index in range(max(0, len(tokens) - 1))]
    seen = []
    for item in singletons + bigrams:
        if item not in seen:
            seen.append(item)
    return seen[:12]


def extract_focus_terms(question_text: str, model_answer: str = "") -> List[str]:
    prompt_tokens = [
        token
        for token in tokenize(question_text)
        if token not in QUESTION_GENERIC_TERMS and len(token) > 2
    ]
    answer_tokens = [token for token in tokenize(model_answer) if len(token) > 2]
    seen: List[str] = []
    for token in prompt_tokens + answer_tokens:
        if token not in seen:
            seen.append(token)
    return seen[:16]


def detect_question_intent(question_text: str, answer_type: Optional[AnswerType] = None) -> str:
    lowered = normalize_text(question_text)
    if answer_type == AnswerType.NUMERICAL:
        return "calculate"
    intent_map = {
        "compare": ("compare", "differentiate", "distinguish"),
        "list": ("list", "mention", "name"),
        "define": ("define", "what is", "meaning of"),
        "justify": ("justify", "why", "reason"),
        "calculate": ("calculate", "solve", "find", "determine"),
        "explain": ("explain", "describe", "discuss", "how"),
    }
    for intent, markers in intent_map.items():
        if any(marker in lowered for marker in markers):
            return intent
    return "general"


def question_relevance_score(question_text: str, student_answer: str, model_answer: str = "") -> float:
    focus_terms = extract_focus_terms(question_text, model_answer)
    if not focus_terms:
        return 0.5 if student_answer.strip() else 0.0
    answer_tokens = set(tokenize(student_answer))
    overlap = len(answer_tokens & set(focus_terms)) / max(1, len(set(focus_terms)))
    return round(min(1.0, overlap * 1.2), 4)


def intent_alignment_score(question_text: str, student_answer: str, answer_type: Optional[AnswerType] = None) -> float:
    intent = detect_question_intent(question_text, answer_type=answer_type)
    normalized = normalize_text(student_answer)
    lines = [line.strip() for line in student_answer.splitlines() if line.strip()]
    if not normalized:
        return 0.0
    if intent == "compare":
        markers = sum(normalized.count(word) for word in ("whereas", "while", "both", "however", "unlike"))
        return min(1.0, 0.45 + markers * 0.18)
    if intent == "list":
        bullets = sum(1 for line in lines if re.match(r"^(\d+[\).:-]|[-*])", line))
        commas = normalized.count(",")
        return min(1.0, 0.35 + bullets * 0.22 + commas * 0.06)
    if intent == "define":
        has_definition = any(token in normalized for token in (" is ", " means ", " refers to ", " can be defined "))
        return 0.82 if has_definition else 0.52
    if intent == "justify":
        reasons = sum(normalized.count(word) for word in ("because", "therefore", "thus", "since", "hence"))
        return min(1.0, 0.4 + reasons * 0.16)
    if intent == "calculate":
        equations = len(re.findall(r"[=+\-*/^]", student_answer))
        return min(1.0, 0.3 + equations * 0.08)
    if intent == "explain":
        sentences = max(1, len(re.findall(r"[.!?]", student_answer)) or len(lines))
        reasons = sum(normalized.count(word) for word in ("because", "therefore", "thus", "so", "which"))
        return min(1.0, 0.35 + min(sentences, 4) * 0.1 + reasons * 0.08)
    return 0.65


def extract_numeric_values(text: str) -> List[float]:
    values: List[float] = []
    for token in re.findall(r"[-+]?\d*\.?\d+", text):
        if token in {"", "+", "-", "."}:
            continue
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def build_ideal_answer_points(model_answer: str, limit: int = 4) -> List[str]:
    sentences = [segment.strip() for segment in re.split(r"(?<=[.!?])\s+|\n+", model_answer) if segment.strip()]
    if sentences:
        return sentences[:limit]
    concepts = extract_focus_terms(model_answer)
    return concepts[:limit]


def _answer_quality_score(student_answer: str) -> float:
    tokens = tokenize(student_answer)
    if not tokens:
        return 0.0
    unique_ratio = len(set(tokens)) / max(1, len(tokens))
    length_score = min(1.0, len(tokens) / 30)
    return round(min(1.0, unique_ratio * 0.55 + length_score * 0.45), 4)


def _token_overlap(left: Iterable[str], right: Iterable[str]) -> float:
    left_set = set(left)
    right_set = set(right)
    if not left_set or not right_set:
        return 0.0
    return len(left_set & right_set) / len(left_set | right_set)


def semantic_similarity(model_answer: str, student_answer: str) -> float:
    model_text = normalize_text(model_answer)
    student_text = normalize_text(student_answer)
    if not model_text or not student_text:
        return 0.0

    base = SequenceMatcher(None, model_text, student_text).ratio()
    overlap = _token_overlap(tokenize(model_text), tokenize(student_text))
    concept_overlap = _token_overlap(extract_concepts(model_text), extract_concepts(student_text))
    return round(min(1.0, (base * 0.35) + (overlap * 0.3) + (concept_overlap * 0.35)), 4)


def detect_structure_score(student_answer: str) -> float:
    lines = [line.strip() for line in student_answer.splitlines() if line.strip()]
    if not lines:
        return 0.0
    markers = sum(1 for line in lines if re.match(r"^(\d+\.|[-*]|step\s+\d+)", line.lower()))
    transitions = sum(student_answer.lower().count(term) for term in ("therefore", "because", "hence", "so"))
    dense_lines = sum(1 for line in lines if len(line.split()) >= 6)
    score = min(1.0, ((markers * 0.25) + (transitions * 0.12) + (dense_lines / max(len(lines), 1))))
    return round(score, 4)


def detect_clarity_score(student_answer: str) -> float:
    words = tokenize(student_answer)
    if not words:
        return 0.0
    sentence_count = max(1, len(re.findall(r"[.!?]", student_answer)))
    avg_sentence_length = len(words) / sentence_count
    repetitions = len(words) - len(set(words))
    raw = 1.0 - min(0.55, repetitions / max(len(words), 1))
    if avg_sentence_length < 3:
        raw -= 0.15
    if avg_sentence_length > 28:
        raw -= 0.1
    return round(max(0.0, min(1.0, raw)), 4)


def run_hybrid_ocr(raw_text: Optional[str], file_path: Optional[str]) -> OcrResponse:
    if raw_text:
        cleaned = repair_ocr_artifacts(raw_text.strip())
        return OcrResponse(
            extracted_text=cleaned,
            confidence=0.99,
            provider="direct_text",
            math_symbols_detected=re.findall(r"[=+\-*/^]", cleaned),
        )

    extracted = storage.read_text(file_path or "")
    if extracted:
        cleaned = repair_ocr_artifacts(extracted)
        return OcrResponse(
            extracted_text=cleaned,
            confidence=0.92 if cleaned else 0.32,
            provider="local_text_reader",
            math_symbols_detected=re.findall(r"[=+\-*/^]", cleaned),
        )

    if settings.enable_real_ocr:
        try:
            import easyocr  # type: ignore  # pragma: no cover

            _ = easyocr
        except Exception:
            pass

    return OcrResponse(
        extracted_text="",
        confidence=0.22,
        provider="fallback_unavailable",
        math_symbols_detected=[],
        needs_human_review=True,
    )


def analyze_semantics(question_text: str, model_answer: str, student_answer: str) -> SemanticResponse:
    repaired_answer = repair_ocr_artifacts(student_answer)
    detected = extract_concepts(repaired_answer)
    expected = extract_focus_terms(question_text, model_answer)
    coverage = _token_overlap(expected, detected)
    model_similarity = semantic_similarity(model_answer, repaired_answer)
    relevance = question_relevance_score(question_text, repaired_answer, model_answer)
    intent = intent_alignment_score(question_text, repaired_answer)
    similarity = round(min(1.0, model_similarity * 0.68 + relevance * 0.18 + intent * 0.14), 4)
    missing = [concept for concept in expected if concept not in set(detected)][:6]
    paraphrase = similarity >= 0.72 or (coverage >= 0.6 and relevance >= 0.58)
    clarity = min(1.0, detect_clarity_score(repaired_answer) * 0.82 + _answer_quality_score(repaired_answer) * 0.18)
    structure = min(1.0, detect_structure_score(repaired_answer) * 0.78 + intent * 0.22)
    return SemanticResponse(
        semantic_similarity=similarity,
        concept_coverage=round(coverage, 4),
        missing_concepts=missing,
        detected_concepts=detected,
        paraphrase_match=paraphrase,
        clarity_score=round(clarity, 4),
        structure_score=round(structure, 4),
    )


def _subjective_pass(request: EvaluationRequest, weights_override: Optional[Dict[str, float]] = None) -> Tuple[float, EvaluationBreakdown]:
    weights = weights_override or request.scheme.rubric_weights
    semantic = request.semantic_analysis
    relevance = question_relevance_score(request.question_text, request.student_answer, request.model_answer)
    intent = intent_alignment_score(request.question_text, request.student_answer, answer_type=request.answer_type)
    correctness = min(1.0, semantic.semantic_similarity * 0.78 + relevance * 0.22)
    completeness = min(1.0, semantic.concept_coverage * 0.78 + intent * 0.22)
    if semantic.paraphrase_match:
        correctness = max(correctness, 0.76)
        completeness = max(completeness, 0.68)
    clarity = min(1.0, semantic.clarity_score * 0.88 + relevance * 0.12)
    structure = min(1.0, semantic.structure_score * 0.8 + intent * 0.2)
    weighted = (
        correctness * weights["correctness"]
        + completeness * weights["completeness"]
        + clarity * weights["clarity"]
        + structure * weights["logical_structure"]
    )
    score = round(weighted * request.scheme.max_marks, 2)
    breakdown = EvaluationBreakdown(
        correctness=round(correctness * request.scheme.max_marks * weights["correctness"], 2),
        completeness=round(completeness * request.scheme.max_marks * weights["completeness"], 2),
        clarity=round(clarity * request.scheme.max_marks * weights["clarity"], 2),
        logical_structure=round(structure * request.scheme.max_marks * weights["logical_structure"], 2),
        step_breakdown=[],
    )
    return score, breakdown


def _safe_math_eval(expression: str) -> Optional[float]:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return None
    allowed_nodes = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Pow,
        ast.USub,
        ast.UAdd,
        ast.Constant,
    )
    if any(not isinstance(node, allowed_nodes) for node in ast.walk(tree)):
        return None
    try:
        value = eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, {})
    except Exception:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _categorize_numeric_step(line: str) -> str:
    lowered = line.lower()
    if "formula" in lowered or re.search(r"[a-z]\s*=\s*[a-z]", lowered):
        return "formula"
    if re.search(r"[a-z]\s*=\s*[0-9]", lowered):
        return "substitution"
    if any(symbol in line for symbol in ("+", "-", "*", "/", "=")):
        return "calculation"
    if lowered.startswith("answer") or lowered.startswith("final"):
        return "final_result"
    return "reasoning"


def _evaluate_numerical(request: EvaluationRequest) -> Tuple[float, EvaluationBreakdown, List[str]]:
    lines = [line.strip() for line in request.student_answer.splitlines() if line.strip()]
    if not lines:
        empty = EvaluationBreakdown(correctness=0.0, completeness=0.0, clarity=0.0, logical_structure=0.0, step_breakdown=[])
        return 0.0, empty, ["No numerical working was found."]

    expected_numbers = extract_numeric_values(request.model_answer)
    student_numbers = extract_numeric_values(request.student_answer)
    expected_final = expected_numbers[-1] if expected_numbers else None
    student_final = student_numbers[-1] if student_numbers else None
    final_match = False
    if expected_final is not None and student_final is not None:
        tolerance = max(0.01, abs(expected_final) * 0.02)
        final_match = abs(expected_final - student_final) <= tolerance

    step_marks = []
    rationales = []
    total = 0.0
    default_step_mark = request.scheme.max_marks / max(1, len(request.scheme.steps) or 4)
    for index, line in enumerate(lines, start=1):
        step_type = _categorize_numeric_step(line)
        score = default_step_mark * 0.7
        if "=" in line:
            _, _, right_side = line.partition("=")
            numeric_result = _safe_math_eval(right_side.strip())
            if numeric_result is not None:
                score = default_step_mark
                rationales.append(f"Step {index} includes a verifiable calculation.")
            else:
                rationales.append(f"Step {index} shows working but could not be fully verified.")
        elif step_type in {"formula", "final_result"}:
            score = default_step_mark * 0.85
            rationales.append(f"Step {index} contributes meaningful mathematical structure.")
        else:
            rationales.append(f"Step {index} provides partial reasoning.")
        total += score
        step_marks.append({"step": index, "type": step_type, "line": line, "awarded": round(score, 2)})

    if expected_final is not None:
        if final_match:
            total = min(request.scheme.max_marks, total + default_step_mark * 0.35)
            rationales.append(f"The final numerical result matches the expected answer ({expected_final:g}).")
        else:
            total = max(0.0, total - default_step_mark * 0.35)
            rationales.append("The working contains useful steps, but the final numerical result does not match the expected answer.")

    max_score = request.scheme.max_marks
    total = round(min(max_score, total), 2)
    breakdown = EvaluationBreakdown(
        correctness=round(total * 0.45, 2),
        completeness=round(total * 0.25, 2),
        clarity=round(total * 0.15, 2),
        logical_structure=round(total * 0.15, 2),
        step_breakdown=step_marks,
    )
    return total, breakdown, rationales


def evaluate_answer(request: EvaluationRequest) -> EvaluationResponse:
    relevance = question_relevance_score(request.question_text, request.student_answer, request.model_answer)
    intent = intent_alignment_score(request.question_text, request.student_answer, answer_type=request.answer_type)
    if request.answer_type == AnswerType.NUMERICAL:
        score_a, breakdown_a, rationales = _evaluate_numerical(request)
        score_b = round(min(request.scheme.max_marks, score_a * 0.9 + request.semantic_analysis.structure_score + intent * 0.4), 2)
        score = round(mean([score_a, score_b]), 2)
        gap = abs(score_a - score_b) / max(request.scheme.max_marks, 1.0)
        confidence = max(0.0, min(1.0, 0.74 + request.semantic_analysis.clarity_score * 0.08 + relevance * 0.08 + intent * 0.08 - gap))
        needs_review = confidence < settings.low_confidence_threshold or gap > settings.arbitration_gap
        return EvaluationResponse(
            score=score,
            max_score=request.scheme.max_marks,
            confidence=round(confidence, 4),
            needs_human_review=needs_review,
            arbitration_used=gap > settings.arbitration_gap,
            summary="Numerical answer was evaluated step by step using working-line analysis, question intent, and final-result validation.",
            breakdown=breakdown_a,
            rationales=rationales + ["Dual validation compared structural, intent-aware, and calculation-based scores."],
        )

    score_a, breakdown_a = _subjective_pass(request)
    alternate_weights = {
        "correctness": 0.35,
        "completeness": 0.35,
        "clarity": 0.2,
        "logical_structure": 0.1,
    }
    score_b, _ = _subjective_pass(request, weights_override=alternate_weights)
    gap = abs(score_a - score_b) / max(request.scheme.max_marks, 1.0)
    final_score = round((score_a + score_b) / 2, 2)
    confidence = max(
        0.0,
        min(
            0.99,
            0.55
            + (request.semantic_analysis.semantic_similarity * 0.2)
            + (request.semantic_analysis.concept_coverage * 0.15)
            + (request.semantic_analysis.clarity_score * 0.05)
            + (relevance * 0.04)
            + (intent * 0.03)
            - gap,
        ),
    )
    needs_review = confidence < settings.low_confidence_threshold or gap > settings.arbitration_gap
    summary = "Answer evaluated using question-aware semantic similarity, concept coverage, relevance to the prompt, clarity, and logical structure."
    rationales = [
        f"Semantic alignment reached {request.semantic_analysis.semantic_similarity:.2f}.",
        f"Concept coverage reached {request.semantic_analysis.concept_coverage:.2f}.",
        f"Question relevance reached {relevance:.2f}.",
        f"Response format matched the question intent at {intent:.2f}.",
        "A secondary scorer cross-checked the rubric for consistency.",
    ]
    if request.semantic_analysis.missing_concepts:
        rationales.append("Important concepts were missing: " + ", ".join(request.semantic_analysis.missing_concepts[:4]))
    return EvaluationResponse(
        score=final_score,
        max_score=request.scheme.max_marks,
        confidence=round(confidence, 4),
        needs_human_review=needs_review,
        arbitration_used=gap > settings.arbitration_gap,
        summary=summary,
        breakdown=breakdown_a,
        rationales=rationales,
    )


def generate_feedback(
    question_text: str,
    model_answer: str,
    student_answer: str,
    evaluation: EvaluationResponse,
    semantic: SemanticResponse,
) -> FeedbackResponse:
    relevance = question_relevance_score(question_text, student_answer, model_answer)
    intent = intent_alignment_score(question_text, student_answer)
    intent_name = detect_question_intent(question_text)
    mistakes = []
    if relevance < 0.45:
        mistakes.append("Parts of the response do not stay closely focused on what the question actually asked.")
    if semantic.missing_concepts:
        mistakes.append("Missing concepts: " + ", ".join(semantic.missing_concepts[:4]))
    if semantic.clarity_score < 0.55:
        mistakes.append("Explanation clarity is low; shorter, direct sentences would help.")
    if semantic.structure_score < 0.55:
        mistakes.append("The answer would score better with explicit step ordering or paragraph structure.")
    if intent < 0.5:
        mistakes.append(f"The response format does not fully match the question style ({intent_name}).")
    if not mistakes:
        mistakes.append("Only minor refinements are needed; the main reasoning is present.")

    suggestions = [
        "State the central concept first, then support it with evidence or steps.",
        "Use one line per reasoning step so the marking engine can verify progress transparently.",
    ]
    if intent_name in {"explain", "justify"}:
        suggestions.append("Use cause-and-effect language such as because, therefore, or hence to show why the answer is correct.")
    if intent_name == "compare":
        suggestions.append("Show both similarities and differences clearly instead of describing only one side.")
    if semantic.missing_concepts:
        suggestions.append("Add the missing core points before expanding into extra detail.")
    if evaluation.needs_human_review:
        suggestions.append("This response has been flagged for human review because confidence is low.")

    positives = []
    if semantic.semantic_similarity >= 0.7:
        positives.append("Your answer stays close to the expected meaning.")
    if relevance >= 0.65:
        positives.append("The response stays focused on the exact question.")
    if semantic.structure_score >= 0.7:
        positives.append("The logical order is strong and easy to follow.")
    if not positives:
        positives.append("You have a workable foundation to build on.")

    return FeedbackResponse(
        mistakes=mistakes,
        correct_method=model_answer,
        improvement_suggestions=suggestions,
        positive_notes=positives,
    )


def detect_plagiarism(student_answer: str, model_answer: str, peer_answers: List[str]) -> PlagiarismResponse:
    similarities = []
    matched_samples = []
    for peer in peer_answers:
        score = semantic_similarity(peer, student_answer)
        similarities.append(score)
        if score >= 0.88:
            matched_samples.append(peer[:140])
    peer_max = max(similarities) if similarities else 0.0
    copied_model = semantic_similarity(model_answer, student_answer) >= 0.95
    risk = "low"
    if copied_model or peer_max >= 0.9:
        risk = "high"
    elif peer_max >= 0.78:
        risk = "medium"
    return PlagiarismResponse(
        peer_similarity_max=round(peer_max, 4),
        copied_from_model_answer=copied_model,
        risk_level=risk,
        matched_samples=matched_samples[:3],
    )


def build_question_analysis(
    *,
    question_text: str,
    model_answer: str,
    student_answer: str,
    evaluation: EvaluationResponse,
    semantic: SemanticResponse,
    feedback: FeedbackResponse,
    answer_type: AnswerType,
    checking_notes: str = "",
    ocr_confidence: Optional[float] = None,
) -> Dict[str, Any]:
    intent = detect_question_intent(question_text, answer_type=answer_type)
    relevance = question_relevance_score(question_text, student_answer, model_answer)
    intent_alignment = intent_alignment_score(question_text, student_answer, answer_type=answer_type)
    awarded: List[str] = []
    deducted: List[str] = []

    if evaluation.breakdown.correctness > 0:
        awarded.append("Marks were awarded for matching the main meaning expected by the question.")
    if semantic.concept_coverage >= 0.55:
        awarded.append("The answer included several of the required concepts or steps.")
    if semantic.clarity_score >= 0.7:
        awarded.append("The writing was clear enough to support confident marking.")
    if semantic.structure_score >= 0.7:
        awarded.append("The answer followed a logical order that made the reasoning easier to verify.")
    if answer_type == AnswerType.NUMERICAL and evaluation.breakdown.step_breakdown:
        awarded.append("Working steps were considered instead of checking only the final result.")

    if relevance < 0.55:
        deducted.append("Some marks were reduced because the answer drifted away from the actual wording or focus of the question.")
    if semantic.missing_concepts:
        deducted.append("Some expected concepts were missing: " + ", ".join(semantic.missing_concepts[:4]) + ".")
    if semantic.clarity_score < 0.55:
        deducted.append("Some marks were reduced because the wording was hard to interpret with confidence.")
    if semantic.structure_score < 0.55:
        deducted.append("The response structure made it harder to verify each idea or step.")
    if evaluation.needs_human_review:
        deducted.append("The system lowered confidence and requested review because the reading or grading signal was uncertain.")

    if not awarded:
        awarded.append("A small amount of credit was still considered for the readable parts of the response.")
    if not deducted:
        deducted.append("Only minor deductions were needed; the response was mostly on track.")

    expected_points = build_ideal_answer_points(model_answer, limit=4)
    what_more = list(dict.fromkeys(feedback.improvement_suggestions + [f"Include this missing idea: {item}" for item in semantic.missing_concepts[:3]]))
    if not what_more:
        what_more = ["Tighten the answer around the question focus and keep the explanation stepwise."]

    reading_summary = "The system could read the answer with stable confidence."
    if ocr_confidence is not None:
        if ocr_confidence >= 0.9:
            reading_summary = "The answer text was read with high confidence."
        elif ocr_confidence >= 0.6:
            reading_summary = "The answer text was readable, but a few OCR-sensitive areas may still need review."
        else:
            reading_summary = "The answer text was difficult to read, so confidence was reduced and human review may be needed."

    teacher_summary = (
        f"This answer to a {intent}-style question earned {evaluation.score:.2f}/{evaluation.max_score:.2f}. "
        f"It stayed on-topic at {relevance:.2f} relevance and matched the expected answer style at {intent_alignment:.2f}."
    )

    return {
        "question_intent": intent,
        "question_relevance": round(relevance, 4),
        "intent_alignment": round(intent_alignment, 4),
        "reading_summary": reading_summary,
        "teacher_summary": teacher_summary,
        "awarded_mark_reasons": awarded,
        "deduction_reasons": deducted,
        "what_more_can_be_written": what_more[:5],
        "ideal_answer_points": expected_points,
        "positive_signals": feedback.positive_notes,
        "mistakes_found": feedback.mistakes,
        "checking_notes": checking_notes,
    }


def build_exam_summary(question_reports: List[Dict[str, Any]], total_score: float, max_score: float, ocr_confidence: float) -> Dict[str, Any]:
    strengths: List[str] = []
    gaps: List[str] = []
    follow_up: List[str] = []

    for item in question_reports:
        analysis = item.get("analysis", {})
        strengths.extend(analysis.get("awarded_mark_reasons", [])[:2])
        gaps.extend(analysis.get("deduction_reasons", [])[:2])
        follow_up.extend(analysis.get("what_more_can_be_written", [])[:2])

    return {
        "overall_summary": f"The paper scored {total_score:.2f} out of {max_score:.2f}. The system combined reading quality, question context, answer relevance, concept coverage, and explanation quality before assigning marks.",
        "ocr_summary": "Answer-sheet reading was stable." if ocr_confidence >= 0.9 else ("Answer-sheet reading was moderate and carefully cross-checked." if ocr_confidence >= 0.6 else "Answer-sheet reading was low-confidence and should be reviewed where needed."),
        "key_strengths": list(dict.fromkeys(strengths))[:4] or ["The paper has at least some readable and gradable content."],
        "key_gaps": list(dict.fromkeys(gaps))[:4] or ["No major weakness dominated the paper."],
        "next_steps": list(dict.fromkeys(follow_up))[:4] or ["Strengthen direct question focus and answer completeness."],
    }
