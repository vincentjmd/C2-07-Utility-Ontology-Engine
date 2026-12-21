"""FastAPI Router for Deterministic Network Hierarchy Retrieval.

Strict constraints:
- Parameterized SQL execution through NetworkRepository.
- Enforces authenticated division scope. Never trusts user-supplied division params.
- Returns explicit HTTP 404 for invalid IDs and HTTP 403 for cross-division access violations.
- Topology gaps returned with explicit status and reason metadata.
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.core.auth import AuthenticatedUser, get_current_user
from backend.app.database import get_async_session
from backend.app.repositories.network_repository import (
    NetworkRepository,
    EntityNotFoundError,
    DivisionAccessDeniedError,
)
from backend.app.schemas.hierarchy import (
    ConsumerUpstreamHierarchyResponse,
    FeederDownstreamTreeResponse,
    SubstationDownstreamTreeResponse,
    TransformerHierarchyResponse,
    PoleConnectedConsumersResponse,
    ConsumerDirectoryResponse,
    ConsumerComplaintItem,
    ComplaintListResponse,
)

router = APIRouter(prefix="/api/v1/network", tags=["Network Hierarchy"])


async def get_authorized_division_scope(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    x_division_scope: Optional[str] = Header(None, alias="X-Division-Scope"),
) -> str:
    """Extract and verify caller division authorization scope.

    SECURITY INVARIANTS:
    1. Verified JWT claims are the SOLE source of division scope (via get_current_user).
    2. Client-controlled headers (such as 'X-Division-Scope' or query params) are NEVER
       trusted as authentication or authorization sources.
    3. Any attempt to supply a conflicting 'X-Division-Scope' header alongside a verified JWT
       is strictly neutralized: only the verified token claim is returned.
    """
    return user.division_scope


INFRASTRUCTURE_TOPOLOGY_ROLES = {"control_room", "field_engineer", "auditor", "dispatcher"}


async def verify_infrastructure_topology_role(
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Enforce RBAC parity with tool_registry for grid infrastructure topology routes."""
    if (user.user_role or "").strip().lower() not in INFRASTRUCTURE_TOPOLOGY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{user.user_role}' is not authorized to access grid infrastructure topology endpoints. "
                "Use consumer-level hierarchy or supply continuity lookups."
            ),
        )
    return user


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------

@router.get(
    "/consumer/{customer_id}/hierarchy",
    response_model=ConsumerUpstreamHierarchyResponse,
    summary="Get upstream hierarchy for a consumer",
    description="Traverse upstream from consumer through service connection, pole, transformer, feeder, to substation.",
)
async def get_consumer_hierarchy(
    customer_id: str,
    division_scope: str = Depends(get_authorized_division_scope),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_consumer_upstream_hierarchy(
            customer_id=customer_id,
            division_scope=division_scope,
        )
    except EntityNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DivisionAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/feeder/{feeder_id}/tree",
    response_model=FeederDownstreamTreeResponse,
    summary="Get downstream tree for a feeder",
    description="Retrieve downstream transformers, poles, and consumer counts under an 11kV feeder.",
)
async def get_feeder_tree(
    feeder_id: str,
    include_consumers: bool = Query(False, description="Whether to include detailed consumer models per pole"),
    division_scope: str = Depends(get_authorized_division_scope),
    _role_user: AuthenticatedUser = Depends(verify_infrastructure_topology_role),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_feeder_downstream_tree(
            feeder_id=feeder_id,
            division_scope=division_scope,
            include_consumers=include_consumers,
        )
    except EntityNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DivisionAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/substation/{substation_id}/tree",
    response_model=SubstationDownstreamTreeResponse,
    summary="Get downstream tree for a substation",
    description="Retrieve downstream feeders, transformers, poles, and consumer counts under a 33/11kV Substation.",
)
@router.get(
    "/substation/{substation_id}/downstream-tree",
    response_model=SubstationDownstreamTreeResponse,
    include_in_schema=False,
)
async def get_substation_tree(
    substation_id: str,
    include_consumers: bool = Query(False, description="Whether to include detailed consumer models per pole"),
    division_scope: str = Depends(get_authorized_division_scope),
    _role_user: AuthenticatedUser = Depends(verify_infrastructure_topology_role),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_substation_downstream_tree(
            substation_id=substation_id,
            division_scope=division_scope,
            include_consumers=include_consumers,
        )
    except EntityNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DivisionAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/transformer/{transformer_id}/hierarchy",
    response_model=TransformerHierarchyResponse,
    summary="Get transformer hierarchy",
    description="Retrieve upstream feeder/substation and downstream poles for a distribution transformer.",
)
async def get_transformer_hierarchy(
    transformer_id: str,
    division_scope: str = Depends(get_authorized_division_scope),
    _role_user: AuthenticatedUser = Depends(verify_infrastructure_topology_role),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_transformer_hierarchy(
            transformer_id=transformer_id,
            division_scope=division_scope,
        )
    except EntityNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DivisionAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/pole/{pole_id}/consumers",
    response_model=PoleConnectedConsumersResponse,
    summary="Get consumers connected to a pole",
    description="List all consumers physically connected to a specified pole.",
)
async def get_pole_consumers(
    pole_id: str,
    division_scope: str = Depends(get_authorized_division_scope),
    _role_user: AuthenticatedUser = Depends(verify_infrastructure_topology_role),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_pole_connected_consumers(
            pole_id=pole_id,
            division_scope=division_scope,
        )
    except EntityNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DivisionAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/consumers",
    response_model=ConsumerDirectoryResponse,
    summary="Search consumers with upstream hierarchy and status",
    description="Search and filter consumers across divisions and localities with pagination.",
)
async def search_consumers(
    query: Optional[str] = Query(None, description="Search query (ID, meter, pole, or name)"),
    division: Optional[str] = Query(None, description="Filter by operational division"),
    locality: Optional[str] = Query(None, description="Filter by locality name"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by connection status (CONNECTED, PENDING_POLE_ALLOCATION)"),
    supply_status_filter: Optional[str] = Query(None, alias="supply_status", description="Filter by supply condition"),
    limit: int = Query(25, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.search_consumers(
            query=query,
            division=division,
            locality=locality,
            status=status_filter,
            supply_status=supply_status_filter,
            limit=limit,
            offset=offset,
            division_scope=user.division_scope,
        )
    except DivisionAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get(
    "/consumer/{customer_id}/complaints",
    response_model=List[ConsumerComplaintItem],
    summary="Get complaints for a consumer",
    description="Retrieve CIS customer complaints linked to an individual consumer.",
)
async def get_consumer_complaints(
    customer_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    repo = NetworkRepository(session)
    try:
        return await repo.get_consumer_complaints(
            customer_id=customer_id,
            division_scope=user.division_scope,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except DivisionAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get(
    "/complaints",
    response_model=ComplaintListResponse,
    summary="List CIS complaints within caller division scope",
    description="Retrieve division-scoped customer complaints for authorized operational and customer-service workspaces.",
)
async def list_complaints(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by complaint status (OPEN, REGISTERED, IN_PROGRESS, CLOSED)"),
    locality: Optional[str] = Query(None, description="Optional locality filter"),
    search: Optional[str] = Query(None, description="Search by complaint docket ID, consumer ID, category, or description"),
    category: Optional[str] = Query(None, description="Optional complaint category filter"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    allowed = {"control_room", "customer_service", "auditor"}
    if user.user_role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.user_role}' is not authorized to view CIS complaint dockets.",
        )
    repo = NetworkRepository(session)
    try:
        return await repo.list_complaints(
            division_scope=user.division_scope,
            status_filter=status_filter,
            locality=locality,
            search=search,
            category=category,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
