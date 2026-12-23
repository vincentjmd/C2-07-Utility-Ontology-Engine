"""FastAPI Router for GIS Spatial Filtering & Map Integration.

Enforces:
1. Strict JWT Authentication & caller division_scope enforcement.
2. Neutralization of client-controlled division headers or query overrides.
3. Post-resolution division filtering ensuring no cross-division leakage.
4. Coordinate validation and RFC 7946 GeoJSON response serialization.
5. Strictly zero consumer PII.
"""

import time
from typing import Any, Dict, List, Literal, Optional, Set
import uuid
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import AuthenticatedUser, get_current_user, sanitize_audit_query
from backend.app.database import get_async_session
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.gis_repository import (
    GisRepository,
    AreaNotFoundError,
    DivisionAccessDeniedError,
    AmbiguousAreaError,
    InvalidCoordinateBoundsError,
)
from backend.app.schemas.gis import (
    BoundingBoxSearchParams,
    GeoJSONFeatureCollection,
)

router = APIRouter(prefix="/api/v1/gis", tags=["GIS Spatial Filtering"])

# Approved role allowlist for GIS endpoints matching tool registry permissions
GIS_ALLOWED_ROLES: Set[str] = {"control_room", "field_engineer", "auditor"}


class GisAuditLogger:
    """Manages dual append-only audit lifecycle (parent query log + child trace) for direct GIS REST endpoints."""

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
    ) -> uuid.UUID:
        if self.logged:
            return self.request_id
        elapsed_ms = int((time.perf_counter() - self.start_time) * 1000)
        try:
            await self.session.rollback()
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
                overall_status="DENIED",
                total_execution_time_ms=elapsed_ms,
            )
            await self.audit_repo.log_tool_trace(
                request_id=self.request_id,
                step_index=1,
                tool_name=self.operation_name,
                tool_parameters=self.parameters,
                tool_policy_decision="DENY",
                denial_reason=denial_reason,
                execution_status="DENIED",
                records_returned_count=0,
                source_record_ids=[],
                execution_time_ms=elapsed_ms,
            )
            self.logged = True
            return self.request_id
        except Exception as audit_err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Audit durability failure: Unable to persist failure audit record: {str(audit_err)}",
                headers={"X-Request-ID": str(self.request_id)},
            )

    async def log_failure(
        self,
        error_summary: str,
    ) -> uuid.UUID:
        if self.logged:
            return self.request_id
        elapsed_ms = int((time.perf_counter() - self.start_time) * 1000)
        try:
            await self.session.rollback()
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
                execution_status="ERROR",
                records_returned_count=0,
                source_record_ids=[],
                execution_time_ms=elapsed_ms,
                error_details=error_summary,
            )
            self.logged = True
            return self.request_id
        except Exception as audit_err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Audit durability failure: Unable to persist failure audit record: {str(audit_err)}",
                headers={"X-Request-ID": str(self.request_id)},
            )


# =============================================================================
# Direct GIS REST Authorization & Audit Architecture Notes
# =============================================================================
# In direct GIS REST endpoints, role authorization and audit logging are strictly
# atomic and coordinated via GisAuditLogger:
#
# When an unauthorized role (e.g. 'customer_service') attempts direct REST access,
# the rejection must be recorded in the append-only audit trail (parent query log
# and child trace) with accurate execution metadata BEFORE returning HTTP 403.
#
# If role authorization were enforced by a pre-handler dependency that immediately
# raises HTTPException(403), FastAPI would terminate request processing before the
# endpoint handler is invoked, making endpoint-scoped audit logging impossible.
#
# Therefore, direct GIS REST endpoints inject:
#   user: AuthenticatedUser = Depends(get_current_user)
# and evaluate role authorization at line 1 of the endpoint handler lifecycle via
# GisAuditLogger.log_denial() BEFORE initializing or invoking any GisRepository methods.
#
# The helper functions verify_gis_role_authorization and get_authorized_division_scope
# are retained below for backward compatibility and standalone sub-dependency callers.
# =============================================================================

async def verify_gis_role_authorization(
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Validate that the authenticated caller has an approved GIS role."""
    if user.user_role not in GIS_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Access denied: User role '{user.user_role}' is not authorized to access GIS endpoints. "
                f"Permitted roles: {sorted(list(GIS_ALLOWED_ROLES))}."
            ),
        )
    return user


async def get_authorized_division_scope(
    request: Request,
    user: AuthenticatedUser = Depends(verify_gis_role_authorization),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
) -> str:
    """Extract and verify caller division authorization scope."""
    return user.division_scope


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------

@router.get(
    "/area/{area_name}/assets",
    response_model=GeoJSONFeatureCollection,
    summary="Search assets in a named geographic area",
    description="Resolves geographic extent from area_boundary and retrieves assets filtered post-resolution by caller division.",
)
async def get_assets_by_area(
    area_name: str,
    request: Request,
    response: Response,
    asset_type: Literal["substation", "transformer", "all"] = Query("all", description="Asset filter"),
    outage_status: Optional[Literal["ALL", "ACTIVE", "RESTORED"]] = Query(
        None,
        description="Optional OMS outage status filter (ALL, ACTIVE, RESTORED)",
    ),
    limit: int = Query(500, ge=1, le=2000, description="Max assets to return"),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
):
    req_uuid = None
    if x_request_id:
        try:
            req_uuid = uuid.UUID(x_request_id)
        except ValueError:
            req_uuid = None
    if not req_uuid:
        req_uuid = uuid.uuid4()

    response.headers["X-Request-ID"] = str(req_uuid)

    sanitized_params = {
        "area_name": area_name,
        "asset_type": asset_type,
        "limit": limit,
    }
    if outage_status:
        sanitized_params["outage_status"] = outage_status
    raw_query = f"{request.method} {request.url.path}"

    audit = GisAuditLogger(
        session=session,
        user=user,
        operation_name="search_assets_by_geographic_area",
        raw_query=raw_query,
        parameters=sanitized_params,
        session_id=x_session_id,
        request_id=req_uuid,
    )

    # 1. Deterministic RBAC Role Allowlist Enforcement
    if user.user_role not in GIS_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to access GIS endpoints. "
            f"Permitted roles: {sorted(list(GIS_ALLOWED_ROLES))}."
        )
        await audit.log_denial(denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(req_uuid)},
        )

    # 2. Extract verified division scope (client-controlled headers strictly neutralized)
    division_scope = user.division_scope

    # 3. Parameterized execution via GisRepository
    repo = GisRepository(session)
    try:
        res = await repo.search_assets_by_geographic_area(
            area_name=area_name,
            division_scope=division_scope,
            asset_type=asset_type,
            limit=limit,
            outage_status=outage_status,
        )
        source_ids = [f.id for f in res.features]
        await audit.log_success(records_returned_count=len(res.features), source_record_ids=source_ids)
        return res
    except DivisionAccessDeniedError as e:
        await audit.log_denial(str(e))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except AreaNotFoundError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except AmbiguousAreaError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except ValueError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except HTTPException:
        raise
    except Exception as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"GIS query error: {str(e)}", headers={"X-Request-ID": str(req_uuid)})


@router.get(
    "/transformer/{transformer_id}/poles",
    response_model=GeoJSONFeatureCollection,
    summary="Get connected poles for a distribution transformer",
    description="Tier 3 on-demand drilldown retrieving physical pole coordinates connected to a specific transformer.",
)
async def get_poles_by_transformer(
    transformer_id: str,
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=2000, description="Max poles to return"),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
):
    req_uuid = None
    if x_request_id:
        try:
            req_uuid = uuid.UUID(x_request_id)
        except ValueError:
            req_uuid = None
    if not req_uuid:
        req_uuid = uuid.uuid4()

    response.headers["X-Request-ID"] = str(req_uuid)

    sanitized_params = {
        "transformer_id": transformer_id,
        "limit": limit,
    }
    raw_query = f"{request.method} {request.url.path}"

    audit = GisAuditLogger(
        session=session,
        user=user,
        operation_name="get_poles_by_transformer",
        raw_query=raw_query,
        parameters=sanitized_params,
        session_id=x_session_id,
        request_id=req_uuid,
    )

    # 1. Deterministic RBAC Role Allowlist Enforcement
    if user.user_role not in GIS_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to access GIS endpoints. "
            f"Permitted roles: {sorted(list(GIS_ALLOWED_ROLES))}."
        )
        await audit.log_denial(denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(req_uuid)},
        )

    # 2. Extract verified division scope (client-controlled headers strictly neutralized)
    division_scope = user.division_scope

    # 3. Parameterized execution via GisRepository
    repo = GisRepository(session)
    try:
        res = await repo.get_poles_by_transformer(
            transformer_id=transformer_id,
            division_scope=division_scope,
            limit=limit,
        )
        source_ids = [f.id for f in res.features]
        await audit.log_success(records_returned_count=len(res.features), source_record_ids=source_ids)
        return res
    except DivisionAccessDeniedError as e:
        await audit.log_denial(str(e))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except AreaNotFoundError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except ValueError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except HTTPException:
        raise
    except Exception as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"GIS query error: {str(e)}", headers={"X-Request-ID": str(req_uuid)})


@router.get(
    "/bounding-box",
    response_model=GeoJSONFeatureCollection,
    summary="Query assets within a custom bounding box",
    description="Retrieves substations and distribution transformers within coordinate bounds, applying caller division scope.",
)
async def get_assets_by_bounding_box(
    request: Request,
    response: Response,
    min_latitude: float = Query(..., ge=-90.0, le=90.0),
    max_latitude: float = Query(..., ge=-90.0, le=90.0),
    min_longitude: float = Query(..., ge=-180.0, le=180.0),
    max_longitude: float = Query(..., ge=-180.0, le=180.0),
    asset_type: Literal["substation", "transformer", "all"] = Query("all"),
    limit: int = Query(500, ge=1, le=2000),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
):
    req_uuid = None
    if x_request_id:
        try:
            req_uuid = uuid.UUID(x_request_id)
        except ValueError:
            req_uuid = None
    if not req_uuid:
        req_uuid = uuid.uuid4()

    response.headers["X-Request-ID"] = str(req_uuid)

    sanitized_params = {
        "min_latitude": min_latitude,
        "max_latitude": max_latitude,
        "min_longitude": min_longitude,
        "max_longitude": max_longitude,
        "asset_type": asset_type,
        "limit": limit,
    }
    raw_query = f"{request.method} {request.url.path}"

    audit = GisAuditLogger(
        session=session,
        user=user,
        operation_name="search_assets_by_bounding_box",
        raw_query=raw_query,
        parameters=sanitized_params,
        session_id=x_session_id,
        request_id=req_uuid,
    )

    if user.user_role not in GIS_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to access GIS endpoints. "
            f"Permitted roles: {sorted(list(GIS_ALLOWED_ROLES))}."
        )
        await audit.log_denial(denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(req_uuid)},
        )

    division_scope = user.division_scope
    repo = GisRepository(session)
    try:
        res = await repo.search_assets_by_bounding_box(
            min_lat=min_latitude,
            max_lat=max_latitude,
            min_lon=min_longitude,
            max_lon=max_longitude,
            division_scope=division_scope,
            asset_type=asset_type,
            limit=limit,
        )
        source_ids = [f.id for f in res.features]
        await audit.log_success(records_returned_count=len(res.features), source_record_ids=source_ids)
        return res
    except InvalidCoordinateBoundsError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except ValueError as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e), headers={"X-Request-ID": str(req_uuid)})
    except HTTPException:
        raise
    except Exception as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"GIS query error: {str(e)}", headers={"X-Request-ID": str(req_uuid)})


@router.get(
    "/areas",
    summary="List authorized area boundaries",
    description="Lists registered geographic areas and bounding boxes visible to caller's division scope.",
)
async def list_authorized_areas(
    request: Request,
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
):
    req_uuid = None
    if x_request_id:
        try:
            req_uuid = uuid.UUID(x_request_id)
        except ValueError:
            req_uuid = None
    if not req_uuid:
        req_uuid = uuid.uuid4()

    response.headers["X-Request-ID"] = str(req_uuid)

    raw_query = f"{request.method} {request.url.path}"
    audit = GisAuditLogger(
        session=session,
        user=user,
        operation_name="list_authorized_areas",
        raw_query=raw_query,
        parameters={},
        session_id=x_session_id,
        request_id=req_uuid,
    )

    if user.user_role not in GIS_ALLOWED_ROLES:
        denial_reason = (
            f"Access denied: User role '{user.user_role}' is not authorized to access GIS endpoints. "
            f"Permitted roles: {sorted(list(GIS_ALLOWED_ROLES))}."
        )
        await audit.log_denial(denial_reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denial_reason,
            headers={"X-Request-ID": str(req_uuid)},
        )

    division_scope = user.division_scope
    repo = GisRepository(session)
    try:
        res = await repo.list_authorized_areas(division_scope=division_scope)
        await audit.log_success(records_returned_count=len(res) if isinstance(res, list) else 1, source_record_ids=[])
        return res
    except HTTPException:
        raise
    except Exception as e:
        await audit.log_failure(str(e))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"GIS query error: {str(e)}", headers={"X-Request-ID": str(req_uuid)})

