"""Schemas for Read-Only Audit Log Inspection and Governance Trace Viewer."""

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class ToolTraceSummary(BaseModel):
    """Child tool execution trace record."""
    model_config = ConfigDict(extra="forbid")

    trace_id: uuid.UUID
    request_id: uuid.UUID
    step_index: int
    tool_name: str
    tool_parameters: Dict[str, Any] = Field(default_factory=dict)
    tool_policy_decision: str
    denial_reason: Optional[str] = None
    execution_status: str
    records_returned_count: int = 0
    source_record_ids: List[str] = Field(default_factory=list)
    execution_time_ms: int
    error_details: Optional[str] = None
    executed_at: datetime


class AuditLogSummary(BaseModel):
    """Parent gateway query audit record."""
    model_config = ConfigDict(extra="forbid")

    request_id: uuid.UUID
    session_id: Optional[str] = None
    user_id: str
    user_role: str
    division_scope: str
    raw_user_query: str
    resolved_intent: Optional[str] = None
    overall_policy_decision: str
    denial_reason: Optional[str] = None
    overall_status: str
    total_execution_time_ms: int
    error_summary: Optional[str] = None
    retrieved_at: datetime


class AuditDetailResponse(BaseModel):
    """Correlated parent query audit log with child execution traces."""
    model_config = ConfigDict(extra="forbid")

    parent: AuditLogSummary
    traces: List[ToolTraceSummary] = Field(default_factory=list)


class PaginatedAuditLogsResponse(BaseModel):
    """Paginated collection of gateway query audit records."""
    model_config = ConfigDict(extra="forbid")

    total: int
    items: List[AuditLogSummary]
    limit: int
    offset: int
