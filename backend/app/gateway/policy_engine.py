"""Deterministic Policy Engine for Utility LLM Gateway.

Enforces zero-trust deterministic validation before any tool is executed against the database:
1. Tool Allowlist Check: Rejects unapproved or out-of-scope tools immediately.
2. Pydantic Schema Validation: Validates strict types and rejects unexpected extra parameters (extra="forbid").
3. Role-Based Access Control (RBAC): Validates caller's verified role against tool permissions.
4. Read-Only Policy Assertion: Rejects any attempt at operational writes, switching, or dispatch.
"""

from typing import Any, Dict, Optional
from pydantic import ValidationError

from backend.app.gateway.tool_registry import ToolRegistry, tool_registry


class PolicyDecision:
    """Outcome of deterministic policy evaluation."""

    def __init__(
        self,
        allowed: bool,
        decision: str,  # "PERMITTED" or "DENIED"
        denial_reason: Optional[str] = None,
        validated_arguments: Optional[Dict[str, Any]] = None,
        failure_kind: Optional[str] = None,
    ):
        self.allowed = allowed
        self.decision = decision
        self.denial_reason = denial_reason
        self.validated_arguments = validated_arguments or {}
        self.failure_kind = failure_kind

    def __repr__(self):
        return f"<PolicyDecision allowed={self.allowed} decision={self.decision} failure_kind={self.failure_kind} denial_reason={self.denial_reason}>"


class PolicyEngine:
    """Deterministic gateway validation engine."""

    def __init__(self, registry: ToolRegistry = tool_registry):
        self.registry = registry

    def evaluate_tool_call(
        self,
        tool_name: str,
        tool_arguments: Dict[str, Any],
        user_role: str,
        user_division_scope: str,
    ) -> PolicyDecision:
        """Validate proposed tool call against security policies before database execution.

        Parameters:
            tool_name: Name of tool proposed by LLM or caller.
            tool_arguments: Raw dictionary of arguments proposed.
            user_role: Caller's verified role from signed JWT.
            user_division_scope: Caller's verified division scope from signed JWT.
        """
        # 1. Tool Allowlist Check
        if not self.registry.is_tool_allowed(tool_name):
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=f"Tool '{tool_name}' is not in the approved gateway allowlist.",
                failure_kind="ALLOWLIST_DENIED",
            )

        tool_def = self.registry.get_tool(tool_name)
        if not tool_def:
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=f"Tool definition for '{tool_name}' not found.",
                failure_kind="ALLOWLIST_DENIED",
            )

        # 2. Role-Based Access Control (RBAC) Check
        if user_role not in tool_def.allowed_roles:
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=(
                    f"Access denied: User role '{user_role}' is not authorized to execute tool '{tool_name}'. "
                    f"Permitted roles: {sorted(list(tool_def.allowed_roles))}."
                ),
                failure_kind="RBAC_DENIED",
            )

        # 3. Pydantic Schema & Type Validation (extra="forbid")
        try:
            validated_model = tool_def.param_model(**tool_arguments)
            validated_args = validated_model.model_dump()
        except ValidationError as e:
            # Extract detailed error descriptions
            errors = [f"{err['loc'][0]}: {err['msg']}" for err in e.errors()]
            is_extra = any(err.get("type") == "extra_forbidden" for err in e.errors())
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=f"Parameter schema validation failed for tool '{tool_name}': {', '.join(errors)}",
                failure_kind="EXTRA_FORBIDDEN" if is_extra else "VALIDATION_ERROR",
            )
        except Exception as e:
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=f"Invalid arguments for tool '{tool_name}': {str(e)}",
                failure_kind="VALIDATION_ERROR",
            )

        # 4. Read-Only Policy Assertion
        # Phase 1 constraint: absolutely no operational writes, crew dispatch, or breaker switching
        forbidden_keywords = {"dispatch", "switch", "modify", "update", "delete", "insert", "create"}
        if any(k in tool_name.lower() for k in forbidden_keywords):
            return PolicyDecision(
                allowed=False,
                decision="DENIED",
                denial_reason=f"Tool '{tool_name}' violates Phase 1 read-only policy boundary.",
                failure_kind="READ_ONLY_VIOLATION",
            )

        # 5. Role-Specific Entity Restrictions
        if tool_name == "count_utility_entities":
            entity_type = validated_args.get("entity_type")
            if user_role == "customer_service" and entity_type in {"pole", "transformer", "feeder", "substation"}:
                return PolicyDecision(
                    allowed=False,
                    decision="DENIED",
                    denial_reason=(
                        f"Direct network infrastructure asset queries for '{entity_type}' are restricted for customer_service role. "
                        f"Permitted entity types for customer_service: consumer, outage."
                    ),
                    failure_kind="RBAC_DENIED",
                )

        # All deterministic checks passed
        return PolicyDecision(
            allowed=True,
            decision="PERMITTED",
            denial_reason=None,
            validated_arguments=validated_args,
        )


# Singleton instance
policy_engine = PolicyEngine()
