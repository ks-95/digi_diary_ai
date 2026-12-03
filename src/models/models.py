# src/models/models.py
import uuid
from datetime import datetime, date
from typing import List, Optional, Dict, Any
from sqlalchemy import (
    String,
    Text,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ARRAY,
    BigInteger,
    Integer,
    JSON,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from utils.db import Base


JSONType = JSONB().with_variant(JSON(), "sqlite")
ARRAYStr = ARRAY(String).with_variant(JSON(), "sqlite")


class Case(Base):
    __tablename__ = "cases"

    case_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    crime_number: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    fir_number: Mapped[str] = mapped_column(String(80), nullable=False)
    police_station: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    district: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    io_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    complainant_father: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    complaint_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    complainant_name: Mapped[str] = mapped_column(String(160), nullable=False)
    complainant_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    complainant_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    offense_sections: Mapped[List[str]] = mapped_column(ARRAYStr, nullable=False, default=list)
    stolen_property_value: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    complaint_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    case_status: Mapped[str] = mapped_column(String(32), default="ACTIVE")
    investigation_domain: Mapped[str] = mapped_column(String(20), default="UNCLASSIFIED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    # Trainable 7-Stage Case Diary Agent fields (additive)
    legal_code: Mapped[str] = mapped_column(String(30), default="BNSS_2023")
    fir_reg_no: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    fir_time: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    gde_reference: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    place_of_occurrence: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    added_sections: Mapped[List[str]] = mapped_column(JSONType, default=list)
    accused_profiles: Mapped[List[Dict[str, Any]]] = mapped_column(JSONType, default=list)
    witness_registry: Mapped[List[Dict[str, Any]]] = mapped_column(JSONType, default=list)
    financial_artifacts: Mapped[Dict[str, Any]] = mapped_column(JSONType, default=dict)
    oc_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    compiled_chargesheet: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONType, nullable=True)

    diaries: Mapped[List["CaseDiary"]] = relationship(
        "CaseDiary",
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="CaseDiary.entry_timestamp.asc()",
    )
    evidence: Mapped[List["CaseEvidence"]] = relationship(
        "CaseEvidence", back_populates="case", cascade="all, delete-orphan"
    )
    seizures: Mapped[List["SeizureRecord"]] = relationship(
        "SeizureRecord", back_populates="case", cascade="all, delete-orphan"
    )
    statements: Mapped[List["StatementRecord"]] = relationship(
        "StatementRecord", back_populates="case", cascade="all, delete-orphan"
    )


class CaseDiary(Base):
    __tablename__ = "case_diaries"

    diary_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    entry_date: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    entry_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    diary_entry_time: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    investigation_summary: Mapped[str] = mapped_column(Text, nullable=False)
    action_taken: Mapped[str] = mapped_column(Text, nullable=False)
    tech_artifacts_obtained: Mapped[dict] = mapped_column(JSONType, default=dict)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    moe_file_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    dsr_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    arrested_accused: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    bailed_accused: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    at_large_accused: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Trainable PRB Form No. 43 Agent fields (additive)
    cd_number_int: Mapped[int] = mapped_column(Integer, default=1)
    cd_number_roman: Mapped[str] = mapped_column(String(16), default="I")
    cd_type: Mapped[str] = mapped_column(String(40), default="SUBSEQUENT_CD")
    place_of_entry: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    sections_snapshot: Mapped[List[str]] = mapped_column(JSONType, default=list)
    entries: Mapped[List[Dict[str, Any]]] = mapped_column(JSONType, default=list)
    attachments: Mapped[List[str]] = mapped_column(JSONType, default=list)
    agent_trace: Mapped[Dict[str, Any]] = mapped_column(JSONType, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), default="GENESIS")
    is_trained: Mapped[bool] = mapped_column(Boolean, default=False)

    case: Mapped["Case"] = relationship("Case", back_populates="diaries")


class SeizureRecord(Base):
    __tablename__ = "seizure_records"

    seizure_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    linked_diary_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    seizure_date: Mapped[str] = mapped_column(String(32), nullable=False)
    seizure_time: Mapped[str] = mapped_column(String(32), default="12:00 hrs")
    place_of_seizure: Mapped[str] = mapped_column(Text, nullable=False)
    seized_from_name: Mapped[str] = mapped_column(String(200), nullable=False)
    seized_from_details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pr_reg_no: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    items: Mapped[List[Dict[str, Any]]] = mapped_column(JSONType, default=list)
    witnesses: Mapped[List[Dict[str, Any]]] = mapped_column(JSONType, default=list)
    seizing_officer: Mapped[str] = mapped_column(String(160), default="SI Investigation Officer")
    videography_ref: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    case: Mapped["Case"] = relationship("Case", back_populates="seizures")


class StatementRecord(Base):
    __tablename__ = "statement_records"

    statement_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    linked_diary_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    person_name: Mapped[str] = mapped_column(String(160), nullable=False)
    person_role: Mapped[str] = mapped_column(String(40), default="WITNESS")
    father_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    age: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    language: Mapped[str] = mapped_column(String(16), default="en")
    statement_date: Mapped[str] = mapped_column(String(32), nullable=False)
    camp_location: Mapped[str] = mapped_column(String(160), default="Cyber Crime P.S")
    legal_section: Mapped[str] = mapped_column(String(60), default="u/s 180 BNSS")
    statement_text: Mapped[str] = mapped_column(Text, nullable=False)
    english_summary: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(160), default="SI Investigation Officer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    case: Mapped["Case"] = relationship("Case", back_populates="statements")


class CaseEvidence(Base):
    __tablename__ = "case_evidence"

    evidence_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False
    )
    artifact_type: Mapped[str] = mapped_column(String(50), nullable=False)
    record_category: Mapped[str] = mapped_column(String(30), default="EVIDENCE", nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    original_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    extracted_details: Mapped[dict] = mapped_column(JSONType, default=dict)
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    case: Mapped["Case"] = relationship("Case", back_populates="evidence")


class CaseDocumentChunk(Base):
    __tablename__ = "case_document_chunks"

    chunk_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("case_evidence.evidence_id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)


class UserSubscription(Base):
    __tablename__ = "user_subscriptions"

    subscription_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(30), default="razorpay", nullable=False)
    provider_subscription_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    plan_id: Mapped[str] = mapped_column(String(100), nullable=False)
    checkout_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="created", nullable=False, index=True)
    period_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_event_at: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class BillingWebhookEvent(Base):
    __tablename__ = "billing_webhook_events"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_subscription_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class TrainingExample(Base):
    __tablename__ = "training_examples"

    example_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    skill_key: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_filename: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    raw_input: Mapped[str] = mapped_column(Text, nullable=False)
    ideal_output: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_patterns: Mapped[Dict[str, Any]] = mapped_column(JSONType, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class LearnedRule(Base):
    __tablename__ = "learned_rules"

    rule_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    skill_key: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(30), default="FORMAT")
    rule_text: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=10)
    source_example_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


class StationLicense(Base):
    __tablename__ = "station_licenses"

    license_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    license_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    station_name: Mapped[str] = mapped_column(String(200), nullable=False)
    district: Mapped[str] = mapped_column(String(120), default="ALL")
    plan_tier: Mapped[str] = mapped_column(String(40), default="STATION_OFFLINE_PRO")
    max_officers: Mapped[int] = mapped_column(Integer, default=25)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    machine_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="active")
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    activated_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


class AgentTelemetryEvent(Base):
    """Strictly zero-PII operational telemetry for data engineering & performance monitoring."""

    __tablename__ = "agent_telemetry_events"

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)
    station_hash: Mapped[str] = mapped_column(String(32), default="anonymous", index=True)
    deployment_mode: Mapped[str] = mapped_column(String(30), default="STATION_OFFLINE")
    skill_key: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    ai_provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model_used: Mapped[str] = mapped_column(String(100), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    rules_applied: Mapped[int] = mapped_column(Integer, default=0)
    exemplars_recalled: Mapped[int] = mapped_column(Integer, default=0)
    officer_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    officer_approved_for_training: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="success")
    error_code: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    app_version: Mapped[str] = mapped_column(String(30), default="2.0.0")
    rule_pack_version: Mapped[str] = mapped_column(String(40), default="wbp-bnss-2026.1")
