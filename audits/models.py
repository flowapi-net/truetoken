from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


def now_utc():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UserEndpoint(Base):
    __tablename__ = "audits_userendpoint"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), default="One-time endpoint")
    session_key: Mapped[str] = mapped_column(String(64), index=True)
    base_url: Mapped[str] = mapped_column(String)
    api_format: Mapped[str] = mapped_column(String(32), default="openai")
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    key_destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    one_time_only: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)

    def destroy_key(self):
        self.encrypted_api_key = ""
        self.key_destroyed_at = now_utc()
        self.updated_at = now_utc()


class BaselineSnapshot(Base):
    __tablename__ = "audits_baselinesnapshot"
    __table_args__ = (Index("audits_baseli_officia_9b58ca_idx", "official_provider", "model_id", "is_active"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    official_provider: Mapped[str] = mapped_column(String(64))
    model_id: Mapped[str] = mapped_column(String(128))
    model_version_label: Mapped[str] = mapped_column(String(128))
    test_set_version: Mapped[str] = mapped_column(String(64), default="alpha-20")
    runs_per_case: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class AuditJob(Base):
    __tablename__ = "audits_auditjob"

    STATUS_PENDING = "pending"
    STATUS_ESTIMATING = "estimating"
    STATUS_AWAITING_CONFIRMATION = "awaiting_user_confirmation"
    STATUS_RUNNING = "running"
    STATUS_SCORING = "scoring"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"

    VALID_TRANSITIONS = {
        STATUS_PENDING: {STATUS_ESTIMATING, STATUS_CANCELLED},
        STATUS_ESTIMATING: {STATUS_AWAITING_CONFIRMATION, STATUS_FAILED, STATUS_CANCELLED},
        STATUS_AWAITING_CONFIRMATION: {STATUS_RUNNING, STATUS_CANCELLED},
        STATUS_RUNNING: {STATUS_SCORING, STATUS_FAILED, STATUS_CANCELLED},
        STATUS_SCORING: {STATUS_COMPLETED, STATUS_FAILED},
        STATUS_COMPLETED: set(),
        STATUS_FAILED: set(),
        STATUS_CANCELLED: set(),
    }

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_key: Mapped[str] = mapped_column(String(64), index=True)
    endpoint_id: Mapped[int | None] = mapped_column(ForeignKey("audits_userendpoint.id"), nullable=True)
    claimed_model: Mapped[str] = mapped_column(String(128))
    request_model: Mapped[str] = mapped_column(String(128), default="")
    audit_mode: Mapped[str] = mapped_column(String(32), default="quick")
    status: Mapped[str] = mapped_column(String(32), default=STATUS_PENDING)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    request_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    actual_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    total_tests: Mapped[int] = mapped_column(Integer, default=0)
    completed_tests: Mapped[int] = mapped_column(Integer, default=0)
    failed_tests: Mapped[int] = mapped_column(Integer, default=0)
    final_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    capability_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    behavioral_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    long_context_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    json_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    metadata_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[str | None] = mapped_column(String(32), nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    suspected_risk_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    baseline_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("audits_baselinesnapshot.id"), nullable=True)
    baseline_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    similarity_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    judge_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    judge_unavailable: Mapped[bool] = mapped_column(Boolean, default=False)
    runs_per_case: Mapped[int] = mapped_column(Integer, default=1)
    test_set_version: Mapped[str] = mapped_column(String(64), default="mvp-48")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    endpoint: Mapped[UserEndpoint | None] = relationship()
    baseline_snapshot: Mapped[BaselineSnapshot | None] = relationship()

    @property
    def effective_request_model(self):
        return self.request_model or self.claimed_model

    @property
    def has_baseline(self):
        return bool(self.baseline_metadata) or self.baseline_snapshot_id is not None

    def get_status_display(self):
        labels = {
            self.STATUS_PENDING: "Pending",
            self.STATUS_ESTIMATING: "Estimating",
            self.STATUS_AWAITING_CONFIRMATION: "Awaiting user confirmation",
            self.STATUS_RUNNING: "Running",
            self.STATUS_SCORING: "Scoring",
            self.STATUS_COMPLETED: "Completed",
            self.STATUS_FAILED: "Failed",
            self.STATUS_CANCELLED: "Cancelled",
        }
        return labels.get(self.status, self.status)

    def transition_to(self, new_status):
        if new_status not in self.VALID_TRANSITIONS[self.status]:
            raise ValueError(f"Invalid status transition: {self.status} -> {new_status}")
        self.status = new_status


class TestCase(Base):
    __tablename__ = "audits_testcase"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(64))
    prompt_template: Mapped[str] = mapped_column(Text)
    expected_behavior: Mapped[str | None] = mapped_column(Text, nullable=True)
    assertion_config: Mapped[dict] = mapped_column(JSON, default=dict)
    judge_config: Mapped[dict] = mapped_column(JSON, default=dict)
    difficulty: Mapped[int] = mapped_column(Integer, default=1)
    discrimination_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    suspected_leaked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class BaselineResult(Base):
    __tablename__ = "audits_baselineresult"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "test_case_id", "run_index", "params_hash", name="audits_baselineresult_snapshot_id_test_case_id_run_index_params_hash_uniq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("audits_baselinesnapshot.id"))
    test_case_id: Mapped[int] = mapped_column(ForeignKey("audits_testcase.id"))
    run_index: Mapped[int] = mapped_column(Integer, default=0)
    params_hash: Mapped[str] = mapped_column(String(128))
    response_text: Mapped[str] = mapped_column(Text)
    raw_response: Mapped[dict] = mapped_column(JSON, default=dict)
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_per_second: Mapped[float | None] = mapped_column(Float, nullable=True)
    behavior_features: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    snapshot: Mapped[BaselineSnapshot] = relationship()
    test_case: Mapped[TestCase] = relationship()


class AuditResult(Base):
    __tablename__ = "audits_auditresult"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("audits_auditjob.id"))
    test_case_id: Mapped[int] = mapped_column(ForeignKey("audits_testcase.id"))
    run_index: Mapped[int] = mapped_column(Integer, default=0)
    prompt_rendered: Mapped[str] = mapped_column(Text)
    params_hash: Mapped[str] = mapped_column(String(128))
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_response: Mapped[dict] = mapped_column(JSON, default=dict)
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_per_second: Mapped[float | None] = mapped_column(Float, nullable=True)
    inter_token_times: Mapped[list] = mapped_column(JSON, default=list)
    finish_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_returned: Mapped[str | None] = mapped_column(String(128), nullable=True)
    assertion_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    judge_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    behavior_features: Mapped[dict] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    job: Mapped[AuditJob] = relationship()
    test_case: Mapped[TestCase] = relationship()


class AuditFinding(Base):
    __tablename__ = "audits_auditfinding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("audits_auditjob.id"))
    finding_type: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    risk_type_hint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    description: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    job: Mapped[AuditJob] = relationship()
