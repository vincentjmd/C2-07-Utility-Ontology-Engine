"""Append-Only Audit Repository for Gateway Query and Tool Execution Logging.

Strict Database Permissions:
- Uses runtime gateway role (gateway_app_role) which has SELECT and INSERT privileges only.
- UPDATE, DELETE, and TRUNCATE are permanently revoked.
- Every gateway request creates a parent audit record (audit.gateway_query_audit_log)
  and 1:N child tool execution traces (audit.tool_execution_trace).
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class AuditRepository:
    """Repository handling append-only audit trail logging."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def log_gateway_query(
        self,
        request_id: uuid.UUID,
        user_id: str,
        user_role: str,
        division_scope: str,
        raw_user_query: str,
        overall_policy_decision: str,  # "PERMIT" or "DENY"
        overall_status: str,  # "SUCCESS", "FAILED", "DENIED"
        total_execution_time_ms: int,
        resolved_intent: Optional[str] = None,
        denial_reason: Optional[str] = None,
        session_id: Optional[str] = None,
        error_summary: Optional[str] = None,
    ) -> uuid.UUID:
        """Insert a parent audit record for an incoming gateway query."""
        now = datetime.now(timezone.utc)
        stmt = text(
            """
            INSERT INTO audit.gateway_query_audit_log (
                request_id, session_id, user_id, user_role, division_scope,
                raw_user_query, resolved_intent, overall_policy_decision, denial_reason,
                overall_status, total_execution_time_ms, error_summary, retrieved_at
            ) VALUES (
                :request_id, :session_id, :user_id, :user_role, :division_scope,
                :raw_user_query, :resolved_intent, :overall_policy_decision, :denial_reason,
                :overall_status, :total_execution_time_ms, :error_summary, :retrieved_at
            );
            """
        )
        params = {
            "request_id": request_id,
            "session_id": session_id,
            "user_id": user_id,
            "user_role": user_role,
            "division_scope": division_scope,
            "raw_user_query": raw_user_query,
            "resolved_intent": (resolved_intent[:64] if resolved_intent else None),
            "overall_policy_decision": overall_policy_decision,
            "denial_reason": denial_reason,
            "overall_status": overall_status,
            "total_execution_time_ms": total_execution_time_ms,
            "error_summary": error_summary,
            "retrieved_at": now,
        }
        await self.session.execute(stmt, params)
        await self.session.commit()
        return request_id

    async def log_tool_trace(
        self,
        request_id: uuid.UUID,
        step_index: int,
        tool_name: str,
        tool_parameters: Dict[str, Any],
        tool_policy_decision: str,  # "PERMIT" or "DENY"
        execution_status: str,  # "SUCCESS", "ERROR", "DENIED"
        execution_time_ms: int,
        records_returned_count: int = 0,
        source_record_ids: Optional[List[str]] = None,
        denial_reason: Optional[str] = None,
        error_details: Optional[str] = None,
    ) -> uuid.UUID:
        """Insert a child tool execution trace linked to the parent query."""
        trace_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        stmt = text(
            """
            INSERT INTO audit.tool_execution_trace (
                trace_id, request_id, step_index, tool_name, tool_parameters,
                tool_policy_decision, denial_reason, execution_status,
                records_returned_count, source_record_ids, execution_time_ms,
                error_details, executed_at
            ) VALUES (
                :trace_id, :request_id, :step_index, :tool_name, CAST(:tool_parameters AS jsonb),
                :tool_policy_decision, :denial_reason, :execution_status,
                :records_returned_count, CAST(:source_record_ids AS jsonb), :execution_time_ms,
                :error_details, :executed_at
            );
            """
        )
        params = {
            "trace_id": trace_id,
            "request_id": request_id,
            "step_index": step_index,
            "tool_name": tool_name,
            "tool_parameters": json.dumps(tool_parameters),
            "tool_policy_decision": tool_policy_decision,
            "denial_reason": denial_reason,
            "execution_status": execution_status,
            "records_returned_count": records_returned_count,
            "source_record_ids": json.dumps(source_record_ids or []),
            "execution_time_ms": execution_time_ms,
            "error_details": error_details,
            "executed_at": now,
        }
        await self.session.execute(stmt, params)
        await self.session.commit()
        return trace_id

    async def get_query_audit_log(self, request_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        """Fetch parent audit log record by request_id."""
        stmt = text(
            """
            SELECT request_id, session_id, user_id, user_role, division_scope,
                   raw_user_query, resolved_intent, overall_policy_decision, denial_reason,
                   overall_status, total_execution_time_ms, error_summary, retrieved_at
            FROM audit.gateway_query_audit_log
            WHERE request_id = :request_id;
            """
        )
        res = await self.session.execute(stmt, {"request_id": request_id})
        row = res.mappings().first()
        return dict(row) if row else None

    async def get_traces_for_request(self, request_id: uuid.UUID) -> List[Dict[str, Any]]:
        """Fetch all child execution traces for a request in sequential order."""
        stmt = text(
            """
            SELECT trace_id, request_id, step_index, tool_name, tool_parameters,
                   tool_policy_decision, denial_reason, execution_status,
                   records_returned_count, source_record_ids, execution_time_ms,
                   error_details, executed_at
            FROM audit.tool_execution_trace
            WHERE request_id = :request_id
            ORDER BY step_index ASC;
            """
        )
        res = await self.session.execute(stmt, {"request_id": request_id})
        return [dict(r) for r in res.mappings().all()]

    async def list_query_audit_logs(
        self,
        limit: int = 50,
        offset: int = 0,
        user_role: Optional[str] = None,
        overall_status: Optional[str] = None,
        policy_decision: Optional[str] = None,
        division_scope: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch paginated parent audit records with optional filters."""
        where_clauses = ["1=1"]
        params: Dict[str, Any] = {"limit": limit, "offset": offset}

        if user_role:
            where_clauses.append("user_role = :user_role")
            params["user_role"] = user_role
        if overall_status:
            where_clauses.append("overall_status = :overall_status")
            params["overall_status"] = overall_status
        if policy_decision:
            where_clauses.append("overall_policy_decision = :policy_decision")
            params["policy_decision"] = policy_decision
        if division_scope and division_scope != "ALL":
            where_clauses.append("division_scope = :division_scope")
            params["division_scope"] = division_scope
        if search and search.strip():
            where_clauses.append(
                "(CAST(request_id AS TEXT) ILIKE :search_q OR raw_user_query ILIKE :search_q OR COALESCE(resolved_intent, '') ILIKE :search_q OR COALESCE(user_id, '') ILIKE :search_q OR COALESCE(user_role, '') ILIKE :search_q OR COALESCE(denial_reason, '') ILIKE :search_q OR COALESCE(error_summary, '') ILIKE :search_q)"
            )
            params["search_q"] = f"%{search.strip()}%"

        where_sql = " AND ".join(where_clauses)

        count_stmt = text(f"SELECT COUNT(*) AS total FROM audit.gateway_query_audit_log WHERE {where_sql};")
        count_res = await self.session.execute(count_stmt, params)
        total = count_res.scalar() or 0

        stmt = text(
            f"""
            SELECT request_id, session_id, user_id, user_role, division_scope,
                   raw_user_query, resolved_intent, overall_policy_decision, denial_reason,
                   overall_status, total_execution_time_ms, error_summary, retrieved_at
            FROM audit.gateway_query_audit_log
            WHERE {where_sql}
            ORDER BY retrieved_at DESC
            LIMIT :limit OFFSET :offset;
            """
        )
        res = await self.session.execute(stmt, params)
        items = [dict(r) for r in res.mappings().all()]
        return {"total": total, "items": items, "limit": limit, "offset": offset}

