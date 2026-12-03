"""LLM-as-a-Judge evaluation request/response contracts."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

DATASET_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.jsonl$"


class EvalMetric(StrEnum):
    FAITHFULNESS = "faithfulness"
    ANSWER_RELEVANCE = "answer_relevance"
    CONTEXT_RECALL = "context_recall"


class EvalRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class EvalSample(BaseModel):
    """One line of a golden JSONL dataset."""

    id: str
    question: str = Field(min_length=1)
    contexts: list[str] = Field(default_factory=list)
    ground_truth: str | None = None
    answer: str | None = Field(
        default=None,
        description="Pre-computed answer. If omitted, it is generated through the gateway.",
    )


class EvalRunRequest(BaseModel):
    dataset: str | None = Field(
        default=None,
        pattern=DATASET_NAME_PATTERN,
        description="JSONL file name inside EVAL_DATASET_DIR (no paths).",
    )
    samples: list[EvalSample] | None = Field(default=None, max_length=500)
    metrics: list[EvalMetric] = Field(default_factory=lambda: list(EvalMetric), min_length=1)
    max_samples: int | None = Field(default=None, ge=1, le=500)
    answer_model: str = Field(default="auto", description="Model used to generate missing answers.")
    tenant_id: str = "evals"

    @model_validator(mode="after")
    def _exactly_one_source(self) -> EvalRunRequest:
        if (self.dataset is None) == (self.samples is None):
            raise ValueError("Provide exactly one of 'dataset' or 'samples'.")
        return self


class MetricScores(BaseModel):
    faithfulness: float | None = Field(default=None, ge=0.0, le=1.0)
    answer_relevance: float | None = Field(default=None, ge=0.0, le=1.0)
    context_recall: float | None = Field(default=None, ge=0.0, le=1.0)


class EvalSampleResult(BaseModel):
    sample_id: str
    scores: MetricScores
    answer: str | None = None
    reasoning: dict[EvalMetric, str] = Field(default_factory=dict)
    error: str | None = None


class EvalRunSummary(BaseModel):
    run_id: str
    status: EvalRunStatus
    dataset: str | None
    judge_provider: str
    judge_model: str
    sample_count: int = Field(ge=0)
    failed_count: int = Field(default=0, ge=0)
    mean_scores: MetricScores
    baseline_run_id: str | None = None
    regressions: dict[EvalMetric, float] = Field(
        default_factory=dict,
        description="Metrics whose mean dropped by more than the regression threshold (delta).",
    )
    started_at: datetime
    finished_at: datetime | None = None
    results: list[EvalSampleResult] = Field(default_factory=list)
