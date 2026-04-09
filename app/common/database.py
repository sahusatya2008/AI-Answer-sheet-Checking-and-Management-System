from __future__ import annotations

import json
from datetime import datetime
from typing import Iterable, List, Optional

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from app.common.config import DATA_DIR, settings


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    exams: Mapped[List["Exam"]] = relationship(back_populates="teacher")
    submissions: Mapped[List["Submission"]] = relationship(back_populates="student")


class Exam(Base):
    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    teacher: Mapped[User] = relationship(back_populates="exams")
    questions: Mapped[List["Question"]] = relationship(back_populates="exam", cascade="all, delete-orphan")


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"))
    prompt: Mapped[str] = mapped_column(Text)
    question_type: Mapped[str] = mapped_column(String(32), default="subjective")
    max_marks: Mapped[float] = mapped_column(Float, default=5.0)
    model_answer: Mapped[str] = mapped_column(Text)
    expected_concepts_json: Mapped[str] = mapped_column(Text, default="[]")
    marking_scheme_json: Mapped[str] = mapped_column(Text, default="{}")
    strictness: Mapped[str] = mapped_column(String(32), default="balanced")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    exam: Mapped[Exam] = relationship(back_populates="questions")
    submissions: Mapped[List["Submission"]] = relationship(back_populates="question", cascade="all, delete-orphan")

    @property
    def expected_concepts(self) -> List[str]:
        return json.loads(self.expected_concepts_json or "[]")

    @property
    def marking_scheme(self) -> dict:
        return json.loads(self.marking_scheme_json or "{}")


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    answer_text: Mapped[str] = mapped_column(Text, default="")
    file_path: Mapped[str] = mapped_column(String(500), default="")
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="queued")
    marks_awarded: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    feedback_summary: Mapped[str] = mapped_column(Text, default="")
    requires_human_review: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    question: Mapped[Question] = relationship(back_populates="submissions")
    student: Mapped[User] = relationship(back_populates="submissions")
    logs: Mapped[List["EvaluationLog"]] = relationship(back_populates="submission", cascade="all, delete-orphan")


class EvaluationLog(Base):
    __tablename__ = "evaluation_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    stage: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    submission: Mapped[Submission] = relationship(back_populates="logs")


class PlagiarismMatch(Base):
    __tablename__ = "plagiarism_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    matched_submission_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    similarity: Mapped[float] = mapped_column(Float)
    source_label: Mapped[str] = mapped_column(String(255), default="internal")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


engine = create_engine(settings.database_url, connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
DB_LOCK_PATH = DATA_DIR / ".db-init.lock"


def _with_db_lock() -> None:
    if not settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
        return

    import fcntl

    DB_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DB_LOCK_PATH.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        Base.metadata.create_all(engine)
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def init_db() -> None:
    _with_db_lock()


def get_session() -> Iterable[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def get_user_by_email(session: Session, email: str) -> Optional[User]:
    return session.scalar(select(User).where(User.email == email.lower()))


def get_question(session: Session, question_id: int) -> Optional[Question]:
    return session.get(Question, question_id)


def get_submission(session: Session, submission_id: int) -> Optional[Submission]:
    return session.get(Submission, submission_id)
