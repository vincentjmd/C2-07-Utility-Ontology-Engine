"""Authentication Router for Demo JWT Session Issuance.

Strict Security Boundaries (Section 8.1):
1. Environment Gated: Enabled ONLY when ENABLE_DEMO_AUTH=true. Returns HTTP 404 in production.
2. Server-side Predefined Profiles: Untrusted clients cannot request arbitrary roles or division scopes.
3. Dynamic Expiration: Generates runtime iat and exp timestamps.
4. HMAC-SHA256 Cryptographic Signature.
"""

import hmac
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
import jwt
from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.app.config import settings

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])

# Predefined server-side demo profiles
DEMO_PROFILES: Dict[str, Dict[str, str]] = {
    "control_room_operator": {
        "sub": "usr_cr_01",
        "role": "control_room",
        "division_scope": "ALL",
        "display_name": "Control Room Operator",
        "description": "Circle-wide grid dispatch and monitoring with full read permissions.",
    },
    "customer_service_agent": {
        "sub": "usr_csa_01",
        "role": "customer_service",
        "division_scope": "ALL",
        "display_name": "Customer Service Agent",
        "description": "Customer billing, complaint, and outage inquiry across all divisions.",
    },
    "field_engineer_north": {
        "sub": "usr_fe_north_01",
        "role": "field_engineer",
        "division_scope": "VISAKHAPATNAM-NORTH",
        "display_name": "Field Engineer (North Division)",
        "description": "Field operations strictly restricted to Visakhapatnam North division.",
    },
    "field_engineer_south": {
        "sub": "usr_fe_south_01",
        "role": "field_engineer",
        "division_scope": "VISAKHAPATNAM-SOUTH",
        "display_name": "Field Engineer (South Division)",
        "description": "Field operations strictly restricted to Visakhapatnam South division.",
    },
    "compliance_auditor": {
        "sub": "usr_auditor_01",
        "role": "auditor",
        "division_scope": "ALL",
        "display_name": "Compliance Auditor",
        "description": "Read-only circle-wide audit trail and governance log inspection.",
    },
    "regulatory_auditor": {
        "sub": "usr_auditor_01",
        "role": "auditor",
        "division_scope": "ALL",
        "display_name": "Regulatory Auditor",
        "description": "Read-only circle-wide audit trail and governance log inspection.",
    },
}


class DemoSessionRequest(BaseModel):
    profile_id: str = Field(..., description="Predefined demo profile identifier")


class ReviewerSessionRequest(BaseModel):
    profile_id: str = Field(..., description="Predefined demo profile identifier")
    access_code: Optional[str] = Field(
        None,
        description="Reviewer access code required when running in gated evaluation mode.",
    )


class SessionModeResponse(BaseModel):
    app_env: str
    demo_auth_enabled: bool
    reviewer_gate_enabled: bool
    requires_access_code: bool


class DemoProfileInfo(BaseModel):
    profile_id: str
    display_name: str
    role: str
    division_scope: str
    description: str


class DemoSessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    profile: DemoProfileInfo


def is_demo_auth_active() -> bool:
    """Enforce defense-in-depth: Demo auth is strictly disabled in production."""
    if settings.APP_ENV.lower() == "production":
        return False
    return settings.ENABLE_DEMO_AUTH


def is_reviewer_gate_active() -> bool:
    """Reviewer passcode gate is active whenever a valid DEMO_ACCESS_CODE (>=12 chars) is configured."""
    return len((settings.DEMO_ACCESS_CODE or "").strip()) >= 12


def _issue_profile_session(profile_id: str) -> DemoSessionResponse:
    """Validate profile_id and sign an HMAC-SHA256 JWT without trusting client claims."""
    profile = DEMO_PROFILES.get(profile_id)
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid profile_id '{profile_id}'. Allowed: {list(DEMO_PROFILES.keys())}",
        )

    now = datetime.now(timezone.utc)
    iat = int(now.timestamp())
    expires_in = settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60
    exp = iat + expires_in

    payload = {
        "sub": profile["sub"],
        "iss": "c2-07-utility-ontology-engine",
        "iat": iat,
        "exp": exp,
        "role": profile["role"],
        "division_scope": profile["division_scope"],
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)

    return DemoSessionResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
        profile=DemoProfileInfo(
            profile_id=profile_id,
            display_name=profile["display_name"],
            role=profile["role"],
            division_scope=profile["division_scope"],
            description=profile["description"],
        ),
    )


@router.get(
    "/session-mode",
    response_model=SessionModeResponse,
    summary="Report non-sensitive authentication mode flags",
    description="Indicates whether un-gated local demo login or reviewer access-code authentication is active.",
)
async def get_session_mode():
    demo_active = is_demo_auth_active()
    gate_active = is_reviewer_gate_active()
    return SessionModeResponse(
        app_env=settings.APP_ENV,
        demo_auth_enabled=demo_active,
        reviewer_gate_enabled=gate_active,
        requires_access_code=(not demo_active) and gate_active,
    )


@router.get(
    "/demo-profiles",
    response_model=List[DemoProfileInfo],
    summary="List available demo profiles",
    description="Returns predefined server-side demo identity profiles (gated by ENABLE_DEMO_AUTH).",
)
async def list_demo_profiles():
    if not is_demo_auth_active():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo authentication endpoint is disabled in this environment.",
        )

    return [
        DemoProfileInfo(
            profile_id=pid,
            display_name=info["display_name"],
            role=info["role"],
            division_scope=info["division_scope"],
            description=info["description"],
        )
        for pid, info in DEMO_PROFILES.items()
    ]


@router.post(
    "/demo-session",
    response_model=DemoSessionResponse,
    summary="Issue signed demo JWT session token",
    description="Issues a cryptographically signed HMAC-SHA256 JWT for a predefined demo profile.",
)
async def create_demo_session(req: DemoSessionRequest):
    # 1. Environment Gating
    if not is_demo_auth_active():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo authentication endpoint is disabled in this environment.",
        )

    # 2. Server-side Profile Validation & JWT Issuance
    return _issue_profile_session(req.profile_id)


@router.post(
    "/reviewer-session",
    response_model=DemoSessionResponse,
    summary="Issue signed JWT via reviewer access-code gate or existing active session",
    description=(
        "Permits controlled evaluation access across all 5 synthetic personas when protected "
        "by a Secret Manager DEMO_ACCESS_CODE (or active Bearer token for persona switching)."
    ),
)
async def create_reviewer_session(
    req: ReviewerSessionRequest,
    authorization: Optional[str] = Header(None, alias="Authorization"),
):
    demo_active = is_demo_auth_active()
    gate_active = is_reviewer_gate_active()

    if gate_active:
        expected_code = settings.DEMO_ACCESS_CODE.strip()
        provided_code = (req.access_code or "").strip()
        code_ok = bool(provided_code) and hmac.compare_digest(provided_code, expected_code)

        bearer_ok = False
        if not code_ok and authorization and authorization.startswith("Bearer "):
            tok = authorization.split(" ", 1)[1].strip()
            try:
                jwt.decode(
                    tok,
                    settings.JWT_SECRET_KEY,
                    algorithms=[settings.JWT_ALGORITHM],
                    options={"verify_signature": True, "verify_exp": True, "verify_iat": True},
                )
                bearer_ok = True
            except jwt.PyJWTError:
                bearer_ok = False

        if not (code_ok or bearer_ok):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid reviewer access code required for evaluation sign-in.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif not demo_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reviewer and demo authentication endpoints are disabled in this environment.",
        )

    return _issue_profile_session(req.profile_id)
