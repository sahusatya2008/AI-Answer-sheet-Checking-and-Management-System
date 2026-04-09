from fastapi import FastAPI

from app.common.domain import MarkingScheme, MarkingStep, StrictnessLevel


app = FastAPI(title="Marking Scheme Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "marking_scheme_engine"}


@app.get("/marking-schemes/default/{question_id}", response_model=MarkingScheme)
def default_scheme(question_id: int) -> MarkingScheme:
    return MarkingScheme(
        question_id=question_id,
        strictness=StrictnessLevel.BALANCED,
        partial_marking=True,
        max_marks=10.0,
        steps=[
            MarkingStep(name="core_accuracy", marks=4.0, description="Core correctness of the answer."),
            MarkingStep(name="coverage", marks=3.0, description="Coverage of expected concepts."),
            MarkingStep(name="clarity", marks=1.5, description="Readable and precise language."),
            MarkingStep(name="structure", marks=1.5, description="Logical structure and organization."),
        ],
    )

