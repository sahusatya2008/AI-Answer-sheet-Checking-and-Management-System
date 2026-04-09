from __future__ import annotations

import json
from pathlib import Path
from typing import List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.config import DATA_DIR, settings
from app.common.database import Submission
from app.common.schemas import PlagiarismMatchResponse, PlagiarismRequest, PlagiarismResponse
from app.common.text_utils import semantic_similarity


def detect_plagiarism(request: PlagiarismRequest, session: Session) -> PlagiarismResponse:
    internal_matches: List[PlagiarismMatchResponse] = []
    submissions = session.scalars(
        select(Submission).where(
            Submission.question_id == request.question_id,
            Submission.id != request.submission_id,
            Submission.extracted_text != "",
        )
    ).all()
    for submission in submissions:
        similarity = semantic_similarity(request.student_answer, submission.extracted_text)
        if similarity >= settings.plagiarism_threshold:
            internal_matches.append(
                PlagiarismMatchResponse(
                    matched_submission_id=submission.id,
                    similarity=round(similarity, 4),
                    source_label="internal",
                )
            )

    corpus_path = DATA_DIR / "reference_corpus.json"
    if corpus_path.exists():
        try:
            corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            corpus = []
        for entry in corpus:
            similarity = semantic_similarity(request.student_answer, entry.get("text", ""))
            if similarity >= settings.plagiarism_threshold:
                internal_matches.append(
                    PlagiarismMatchResponse(
                        matched_submission_id=None,
                        similarity=round(similarity, 4),
                        source_label=entry.get("source", "external"),
                    )
                )

    internal_matches = sorted(internal_matches, key=lambda match: match.similarity, reverse=True)[:5]
    return PlagiarismResponse(flagged=bool(internal_matches), matches=internal_matches)
