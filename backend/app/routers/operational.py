"""FastAPI Router for Cross-System Operational Queries (CIS, OMS, WFM) & Conflict Detection.

Enforces:
1. Strict JWT Authentication & caller division_scope enforcement.
2. Independent RBAC role allowlist validation matching Tool Registry permissions:
   - Consumer Outage Status: control_room, field_engineer, customer_service, auditor
   - Outage Details: control_room, field_engineer, auditor (customer_service strictly denied 403)
3. Neutralization of client-controlled division headers or query overrides.
4. Deterministic append-only dual audit trail logging (parent query log + child trace).
5. Zero invented values: restoration_at remains None if missing or active.
"""

from datetime import datetime, timezone
import time
from typing import Any, Dict, List, Optional, Set
import uuid
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import AuthenticatedUser, get_current_user, sanitize_audit_query
from backend.app.database import get_async_session
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.operational_repository import (
    OperationalRepository,
    EntityNotFoundError,
    DivisionAccessDeniedError,
)
from backend.app.schemas.operational import (
    GetConsumerOutageStatusParams,
    GetOutageDetailsParams,
    ConsumerOutageStatusResponse,
    OutageDetailsResponse,
    WorkOrderListResponse,
)

router = APIRouter(prefix="/api/v1/operational", tags=["Operational Queries & Conflict Detection"])

# Role allowlists matching gateway tool permissions
CONSUMER_OUTAGE_ALLOWED_ROLES: Set[str] = {"control_room", "field_engineer", "customer_service", "auditor"}
OUTAGE_DETAILS_ALLOWED_ROLES: Set[str] = {"control_room", "field_engineer", "auditor"}


class OperationalAuditLogger:
    """Manages dual append-only audit lifecycle (parent query log + child trace) for direct operational REST endpoints."""

    def __init__(
        self,
        session: AsyncSession,
        user: AuthenticatedUser,
        operation_name: str,
        raw_query: str,
        parameters: Dict[str, Any],
        session_id: Optional[str] = None,
        request_id: Optional[uuid.UUID] = None,
    ):
        self.session = session
        self.user = user
        self.operation_name = operation_name
        self.raw_query = sanitize_audit_query(raw_query)
        self.parameters = parameters
        self.session_id = session_id
        self.request_id = request_id or uuid.uuid4()
        self.start_time = time.perf_counter()
        self.audit_repo = AuditRepository(session)
        self.logged = False

    async def log_success(
        self,
        records_returned_count: int,
        source_record_ids: List[str],
    ) -> uuid.UUID:
        if self.logged:
            return self.request_id
        elapsed_ms = int((time.perf_counter() - self.start_time) * 1000)
        try:
            await self.audit_repo.log_gateway_query(
                request_id=self.request_id,
                session_id=self.session_id,
                user_id=self.user.user_id,
                user_role=self.user.user_role,
                division_scope=self.user.division_scope,
                raw_user_query=self.raw_query,
                resolved_intent=self.operation_name,
                overall_policy_decision="PERMIT",
                overall_status="SUCCESS",
                total_execution_time_ms=elapsed_ms,
            )
            await self.audit_repo.log_tool_trace(
                request_id=self.request_id,
                step_index=1,
                tool_name=self.operation_name,
                tool_parameters=self.parameters,
                tool_policy_decision="PERMIT",
                execution_status="SUCCESS",
                records_returned_count=records_returned_count,
                source_record_ids=source_record_ids,
                execution_time_ms=elapsed_ms,
            )
            self.logged = True
            return self.request_id
        except Exception as audit_err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Audit durability failure: Unable to persist audit log: {str(audit_err)}",
                headers={"X-Request-ID": str(self.request_id)},
            )

    async def log_denial(
        self,
        denial_reason: str,
        execution_status: str = "DENIED",
        records_returned_count: int = 0,
        source_record_ids: Optional[List[str]] = None,
    ) -> uuid.UUID:
        if self.logged:
            return self.request_id
        elapsed_ms = int((time.perf_counter() - self.start_time) * 1000)
        try:
            await self.audit_repo.log_gateway_query(
                request_id=self.request_id,
                session_id=self.session_id,
                user_id=self.user.user_id,
                user_role=self.user.user_role,
                division_scope=self.user.division_scope,
                raw_user_query=self.raw_query,
                resolved_intent=self.operation_name,
                overall_policy_decision="DENY",
                denial_reason=denial_reason,
                overall_status=execution_status,
                total_execution_time_ms=elapsed_ms,
            )
            await self.audit_repo.log_tool_trace(
                request_id=self.request_id,
                step_index=1,
                tool_name=self.operation_name,
                tool_parameters=self.parameters,
                tool_policy_decision="DENY",
                execution_status=execution_status,
                records_returned_count=records_returned_count,
                source_record_ids=source_record_ids or [],
                execution_time_ms=elapsed_ms,
                denial_reason=denial_reason,
            )
            self.logged = True
            return self.request_id
        except Exception as audit_err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Audit durability failure: Unable to log denial: {str(audit_err)}",
                headers={"X-Request-ID": str(self.request_id)},
            )

    async def log_failure(
        self,
        error_summary: str,
        records_returned_count: int = 0,
        source_record_ids: Optional[List[str]] = None,
    ) -> uuid.UUID:
        if self.logged:
            return self.request_id
        elapsed_ms = int((time.perf_counter() - self.start_time) * 1000)
        try:
            await self.audit_repo.log_gateway_query(
                request_id=self.request_id,
                session_id=self.session_id,
                user_id=self.user.user_id,
                user_role=self.user.user_role,
                division_scope=self.user.division_scope,
                raw_user_query=self.raw_query,
                resolved_intent=self.operation_name,
                overall_policy_decision="PERMIT",
                overall_status="FAILED",
                error_summary=error_summary,
                total_execution_time_ms=elapsed_ms,
            )
            await self.audit_repo.log_tool_trace(
                request_id=self.request_id,
                step_index=1,
                tool_name=self.operation_name,
                tool_parameters=self.parameters,
                tool_policy_decision="PERMIT",
                execution_status="FAILED",
                records_returned_count=records_returned_count,
                source_record_ids=source_record_ids or [],
                execution_time_ms=elapsed_ms,
                error_details=error_summary,
            )
            self.logged = True
            return self.request_id
        except Exception as audit_err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Audit durability failure: Unable to log failure: {str(audit_err)}",
                headers={"X-Request-ID": str(self.request_id)},
            )


@router.get(
    "/consumer/{customer_id}/outage-status",
    response_model=ConsumerOutageStatusResponse,
    summary="Direct REST retrieval for consumer outage status",
    description="Deterministic cross-system query retrieving consumer network hierarchy, applicable outages, work orders, complaints, and detected conflicts.",
)
async def get_consumer_outage_status_endpoint(
    customer_id: str,
    response: Response,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_override: Optional[str] = Header(None, alias="X-Division-Override"),
):
    # 1. Parameter Validation
    try:
        validated_params = GetConsumerOutageStatusParams(customer_id=customer_id)
        canonical_cust_id = validated_params.customer_id
    except Exception as val_err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid parameter format: {str(val_err)}",
        )

    # 2. Audit Logger Initialization
    audit_logger = OperationalAuditLogger(
        session=session,
        user=user,
        operation_name="get_consumer_outage_status",
        raw_query=str(request.url),
        parameters={"customer_id": canonical_cust_id},
    )

    # 3. RBAC Role Allowlist Check
    if user.user_role not in CONSUMER_OUTAGE_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to execute operational endpoint. "
            f"Permitted roles: {sorted(list(CONSUMER_OUTAGE_ALLOWED_ROLES))}."
        )
        await audit_logger.log_denial(denial_reason=denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )

    # 4. Strict Division Scope from Verified JWT Claims
    division_scope = user.division_scope

    # 5. Execute Repository Query
    repo = OperationalRepository(session)
    try:
        res = await repo.get_consumer_outage_status(
            customer_id=canonical_cust_id,
            division_scope=division_scope,
            caller_role=user.user_role,
        )

        source_ids = [res.customer.customer_id]
        if res.service_connection:
            source_ids.append(res.service_connection.connection_id)
        if res.network_path.pole_id:
            source_ids.append(res.network_path.pole_id)
        if res.network_path.transformer_id:
            source_ids.append(res.network_path.transformer_id)
        if res.network_path.feeder_id:
            source_ids.append(res.network_path.feeder_id)
        for o in res.outages:
            source_ids.append(o.outage_id)
            for w in o.work_orders:
                source_ids.append(w.work_order_id)
        for c in res.complaints:
            source_ids.append(c.complaint_id)

        deduped_ids = list(dict.fromkeys(source_ids))

        req_id = await audit_logger.log_success(
            records_returned_count=len(res.outages),
            source_record_ids=deduped_ids,
        )
        response.headers["X-Request-ID"] = str(req_id)
        return res

    except EntityNotFoundError as e:
        await audit_logger.log_failure(error_summary=str(e), source_record_ids=[canonical_cust_id])
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )
    except DivisionAccessDeniedError as e:
        await audit_logger.log_denial(
            denial_reason=str(e),
            source_record_ids=[canonical_cust_id],
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )
    except Exception as e:
        await audit_logger.log_failure(error_summary=str(e), source_record_ids=[canonical_cust_id])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Operational query execution error: {str(e)}",
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )


@router.get(
    "/outage/{outage_id}",
    response_model=OutageDetailsResponse,
    summary="Direct REST retrieval for outage details",
    description="Deterministic query retrieving single OMS outage record, affected assets, WFM work orders, CIS complaints, and detected conflicts.",
)
async def get_outage_details_endpoint(
    outage_id: str,
    response: Response,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_override: Optional[str] = Header(None, alias="X-Division-Override"),
):
    # 1. Parameter Validation
    try:
        validated_params = GetOutageDetailsParams(outage_id=outage_id)
        canonical_outage_id = validated_params.outage_id
    except Exception as val_err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid parameter format: {str(val_err)}",
        )

    # 2. Audit Logger Initialization
    audit_logger = OperationalAuditLogger(
        session=session,
        user=user,
        operation_name="get_outage_details",
        raw_query=str(request.url),
        parameters={"outage_id": canonical_outage_id},
    )

    # 3. RBAC Role Allowlist Check (customer_service is DENIED)
    if user.user_role not in OUTAGE_DETAILS_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to execute operational outage drilldown. "
            f"Permitted roles: {sorted(list(OUTAGE_DETAILS_ALLOWED_ROLES))}."
        )
        await audit_logger.log_denial(denial_reason=denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )

    # 4. Strict Division Scope from Verified JWT Claims
    division_scope = user.division_scope

    # 5. Execute Repository Query
    repo = OperationalRepository(session)
    try:
        res = await repo.get_outage_details(
            outage_id=canonical_outage_id,
            division_scope=division_scope,
        )

        source_ids = [res.outage_id]
        if res.affected_transformer_id:
            source_ids.append(res.affected_transformer_id)
        if res.affected_feeder_id:
            source_ids.append(res.affected_feeder_id)
        for w in res.work_orders:
            source_ids.append(w.work_order_id)
        for c in res.complaints:
            source_ids.append(c.complaint_id)

        deduped_ids = list(dict.fromkeys(source_ids))

        req_id = await audit_logger.log_success(
            records_returned_count=1 + len(res.work_orders),
            source_record_ids=deduped_ids,
        )
        response.headers["X-Request-ID"] = str(req_id)
        return res

    except EntityNotFoundError as e:
        await audit_logger.log_failure(error_summary=str(e), source_record_ids=[canonical_outage_id])
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )
    except DivisionAccessDeniedError as e:
        await audit_logger.log_denial(
            denial_reason=str(e),
            source_record_ids=[canonical_outage_id],
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )
    except Exception as e:
        await audit_logger.log_failure(error_summary=str(e), source_record_ids=[canonical_outage_id])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Operational query execution error: {str(e)}",
            headers={"X-Request-ID": str(audit_logger.request_id)},
        )


@router.get(
    "/work-orders",
    response_model=WorkOrderListResponse,
    summary="List WFM work orders within caller division scope",
    description="Retrieve division-scoped WFM work orders joined with OMS outage & transformer context.",
)
async def list_work_orders_endpoint(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by WFM status (OPEN, ON_SITE, ASSIGNED, COMPLETED, etc.)"),
    priority: Optional[str] = Query(None, description="Filter by priority (CRITICAL, HIGH, MEDIUM, LOW)"),
    locality: Optional[str] = Query(None, description="Optional locality filter"),
    work_order_id: Optional[str] = Query(None, description="Optional work order ID or search term"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    if user.user_role not in OUTAGE_DETAILS_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.user_role}' is not authorized to view operational WFM work orders.",
        )
    repo = OperationalRepository(session)
    try:
        return await repo.list_work_orders(
            division_scope=user.division_scope,
            status_filter=status_filter,
            priority=priority,
            locality=locality,
            work_order_id=work_order_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
