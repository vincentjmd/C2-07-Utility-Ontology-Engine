import uuid
from sqlalchemy import (
    Column,
    String,
    Integer,
    Text,
    DateTime,
    ForeignKey,
    Index,
    func,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from backend.app.models.base import Base


class GatewayQueryAuditLog(Base):
    __tablename__ = "gateway_query_audit_log"
    __table_args__ = (
        Index("idx_audit_user", "user_id"),
        Index("idx_audit_decision", "overall_policy_decision"),
        Index("idx_audit_retrieved_at", "retrieved_at"),
        {"schema": "audit"},
    )

    request_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(String(64), nullable=True)
    user_id = Column(String(64), nullable=False)
    user_role = Column(String(32), nullable=False)
    division_scope = Column(String(32), nullable=False)
    raw_user_query = Column(Text, nullable=False)
    resolved_intent = Column(String(64), nullable=True)
    overall_policy_decision = Column(String(16), nullable=False)  # ALLOWED, DENIED
    denial_reason = Column(Text, nullable=True)
    overall_status = Column(String(16), nullable=False)  # SUCCESS, PARTIAL_SUCCESS, FAILED, DENIED
    total_execution_time_ms = Column(Integer, nullable=False)
    error_summary = Column(Text, nullable=True)
    retrieved_at = Column(DateTime(timezone=True), nullable=False, default=func.clock_timestamp())


class ToolExecutionTrace(Base):
    __tablename__ = "tool_execution_trace"
    __table_args__ = (
        Index("idx_trace_request", "request_id"),
        Index("idx_trace_tool", "tool_name"),
        Index("idx_trace_status", "execution_status"),
        {"schema": "audit"},
    )

    trace_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(
        UUID(as_uuid=True),
        ForeignKey("audit.gateway_query_audit_log.request_id", ondelete="RESTRICT"),
        nullable=False,
    )
    step_index = Column(Integer, nullable=False)
    tool_name = Column(String(64), nullable=False)
    tool_parameters = Column(JSONB, nullable=False)
    tool_policy_decision = Column(String(16), nullable=False)  # ALLOWED, DENIED
    denial_reason = Column(Text, nullable=True)
    execution_status = Column(String(16), nullable=False)  # SUCCESS, FAILED, SKIPPED
    records_returned_count = Column(Integer, nullable=False, default=0)
    source_record_ids = Column(JSONB, nullable=True)
    execution_time_ms = Column(Integer, nullable=False)
    error_details = Column(Text, nullable=True)
    executed_at = Column(DateTime(timezone=True), nullable=False, default=func.clock_timestamp())
