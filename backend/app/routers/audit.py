"""FastAPI Router for Read-Only Governance & Audit Trail Inspection.

Security Invariants:
1. Strict JWT Authentication via get_current_user.
2. RBAC Allowlist: auditor, control_room only. customer_service and field_engineer are strictly denied (HTTP 403).
3. Parameterized SQL queries only (via AuditRepository). No arbitrary or raw SQL.
4. Division scope filtering: Users with regional scope cannot view audit logs from other divisions.
5. Append-only guarantee: Absolutely no write, update, or delete operations exposed.
"""

from typing import Optional, Set
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import AuthenticatedUser, get_current_user
from backend.app.database import get_async_session
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.schemas.audit import (
    AuditDetailResponse,
    AuditLogSummary,
    PaginatedAuditLogsResponse,
    ToolTraceSummary,
)

router = APIRouter(prefix="/api/v1/audit", tags=["Governance & Audit Trail"])

AUDIT_VIEW_ALLOWED_ROLES: Set[str] = {"auditor", "control_room"}


def verify_audit_role_authorization(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    """RBAC boundary: Only compliance auditors and control room operators can inspect audit logs."""
    if user.user_role not in AUDIT_VIEW_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Access denied: Role '{user.user_role}' is not authorized to inspect audit logs. "
                f"Authorized roles: {sorted(list(AUDIT_VIEW_ALLOWED_ROLES))}."
            ),
        )
    return user


@router.get(
    "/logs",
    response_model=PaginatedAuditLogsResponse,
    summary="List paginated gateway query audit records",
    description="Retrieve paginated parent audit records with optional status, role, and division filters.",
)
async def list_audit_logs(
    limit: int = Query(50, ge=1, le=100, description="Page limit (max 100)"),
    offset: int = Query(0, ge=0, description="Page offset"),
    user_role: Optional[str] = Query(None, description="Filter by user role"),
    overall_status: Optional[str] = Query(None, description="Filter by overall status (SUCCESS, DENIED, FAILED)"),
    policy_decision: Optional[str] = Query(None, description="Filter by policy decision (PERMIT, DENY)"),
    search: Optional[str] = Query(None, description="Search by request_id, raw query text, resolved intent, user_id, or reason"),
    user: AuthenticatedUser = Depends(verify_audit_role_authorization),
    session: AsyncSession = Depends(get_async_session),
):
    # Enforce division scoping: If the caller's verified division scope is not 'ALL',
    # they can only view audit logs generated within their authorized division.
    effective_division = user.division_scope if user.division_scope != "ALL" else None

    repo = AuditRepository(session)
    result = await repo.list_query_audit_logs(
        limit=limit,
        offset=offset,
        user_role=user_role,
        overall_status=overall_status,
        policy_decision=policy_decision,
        division_scope=effective_division,
        search=search,
    )

    items = [AuditLogSummary(**r) for r in result["items"]]
    return PaginatedAuditLogsResponse(
        total=result["total"],
        items=items,
        limit=result["limit"],
        offset=result["offset"],
    )


@router.get(
    "/logs/{request_id}",
    response_model=AuditDetailResponse,
    summary="Get correlated parent audit log and child tool execution traces",
    description="Retrieve a single query audit log with its correlated child tool execution traces.",
)
async def get_audit_log_detail(
    request_id: uuid.UUID,
    user: AuthenticatedUser = Depends(verify_audit_role_authorization),
    session: AsyncSession = Depends(get_async_session),
):
    repo = AuditRepository(session)
    parent = await repo.get_query_audit_log(request_id)
    if not parent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit record for request_id '{request_id}' not found.",
        )

    # Division scope boundary check
    if user.division_scope != "ALL" and parent["division_scope"] != user.division_scope:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Access denied: Audit log belongs to division '{parent['division_scope']}', "
                f"which is outside caller authorized scope '{user.division_scope}'."
            ),
        )

    traces = await repo.get_traces_for_request(request_id)

    return AuditDetailResponse(
        parent=AuditLogSummary(**parent),
        traces=[ToolTraceSummary(**t) for t in traces],
    )
