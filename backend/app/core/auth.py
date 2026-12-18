"""Shared JWT Authentication and Security Verification Module.

Enforces zero-trust authentication across all domain and gateway endpoints:
1. Pinned Signing Algorithm: Strictly verifies HS256 as configured.
2. Cryptographic Signature & Expiry Check: Validates signature and enforces expiration.
3. Standard & Application Claims: Extracts sub (user_id), role, and division_scope.
4. Header Forgery Neutralization: Client-supplied headers (e.g. X-Division-Scope) are strictly ignored.
5. Query Sanitization: Strips sensitive credentials/tokens before audit persistence.
"""

import re
from typing import Optional
import jwt
from fastapi import Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.app.config import settings


class AuthenticatedUser(BaseModel):
    """Verified identity context extracted solely from cryptographically signed JWT."""
    user_id: str = Field(..., description="Unique subject identifier (sub)")
    user_role: str = Field(..., description="Role authorization claim")
    division_scope: str = Field(..., description="Geographic/division authorization boundary")


def sanitize_audit_query(query: str) -> str:
    """Scrub sensitive credentials, bearer tokens, passwords, and API keys from raw queries."""
    if not query:
        return ""
    # Scrub Bearer tokens: Bearer <jwt-or-token>
    s = re.sub(
        r"Bearer\s+[A-Za-z0-9\-._~+/]+=*",
        "Bearer [REDACTED_TOKEN]",
        query,
        flags=re.IGNORECASE,
    )
    # Scrub passwords and sensitive key assignments
    s = re.sub(
        r"(password|secret|token|api[_-]?key)\s*[:=]\s*\S+",
        r"\1: [REDACTED]",
        s,
        flags=re.IGNORECASE,
    )
    return s


async def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> AuthenticatedUser:
    """Validate Bearer JWT and return verified AuthenticatedUser.

    SECURITY INVARIANTS:
    1. Header must be present and prefixed with 'Bearer '.
    2. JWT algorithm is strictly pinned to settings.JWT_ALGORITHM.
    3. Verifies signature, expiry (exp), and issue time (iat).
    4. Extracts verified claims (sub, role, division_scope). Missing claims result in 403 Forbidden.
    5. No client-controlled header or body parameter can override verified claims.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required: Missing Bearer token in Authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
            },
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidAlgorithmError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token signing algorithm: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired authentication token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    user_role = payload.get("role")
    division_scope = payload.get("division_scope")

    if not user_id or not user_role or not division_scope:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Token missing required claims (sub, role, division_scope).",
        )

    return AuthenticatedUser(
        user_id=str(user_id).strip(),
        user_role=str(user_role).strip(),
        division_scope=str(division_scope).strip(),
    )
