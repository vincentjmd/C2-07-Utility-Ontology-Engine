"""Structured Intermediate Representation (SIR) and Semantic Intent Parser.

Provides:
1. Strongly typed Pydantic intermediate representation (SemanticQueryIntent).
2. Syntactic operation classification (COUNT, LIST, DETAIL, RELATIONSHIP, STATUS, PERMISSION_LOOKUP).
3. Entity type resolution across supported utility ontology entities.
4. Constraint preservation (geographic area, division scope, status, canonical and human-readable IDs).
5. Ambiguity detection and structured clarification prompts (never fabricates entity IDs).
"""

from enum import Enum
import re
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field


class QueryOperation(str, Enum):
    COUNT = "COUNT"
    LIST = "LIST"
    DETAIL = "DETAIL"
    HIERARCHY = "HIERARCHY"
    RELATIONSHIP = "RELATIONSHIP"
    STATUS = "STATUS"
    AGGREGATE = "AGGREGATE"
    COMPARE = "COMPARE"
    TREND = "TREND"
    EXPLANATION = "EXPLANATION"
    PERMISSION_LOOKUP = "PERMISSION_LOOKUP"
    SYSTEM_IDENTITY = "SYSTEM_IDENTITY"
    SYSTEM_HELP = "SYSTEM_HELP"
    ROLE_CAPABILITIES = "ROLE_CAPABILITIES"
    GEOGRAPHIC_COVERAGE = "GEOGRAPHIC_COVERAGE"
    ASSET_EXISTENCE = "ASSET_EXISTENCE"
    UNSUPPORTED_REQUEST = "UNSUPPORTED_REQUEST"


class EntityType(str, Enum):
    POLE = "POLE"
    TRANSFORMER = "TRANSFORMER"
    FEEDER = "FEEDER"
    SUBSTATION = "SUBSTATION"
    CONSUMER = "CONSUMER"
    SERVICE_CONNECTION = "SERVICE_CONNECTION"
    OUTAGE = "OUTAGE"
    WORK_ORDER = "WORK_ORDER"
    COMPLAINT = "COMPLAINT"
    AREA_BOUNDARY = "AREA_BOUNDARY"
    SYSTEM_PERMISSIONS = "SYSTEM_PERMISSIONS"
    UNKNOWN = "UNKNOWN"


class SemanticQueryIntent(BaseModel):
    """Immutable structured intermediate representation of parsed user intent."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_query: str = Field(..., description="Original raw user query string")
    operation: QueryOperation = Field(..., description="Classified intent operation")
    target_entity: EntityType = Field(..., description="Target primary entity type")
    source_entity: Optional[EntityType] = Field(None, description="Source entity for relationship queries")
    entity_identifier: Optional[str] = Field(None, description="Explicitly extracted canonical ID or code (never fabricated)")
    geographic_scope: Optional[str] = Field(None, description="Extracted locality or circle area name")
    division_scope: Optional[str] = Field(None, description="Extracted or caller division scope")
    status_filter: Optional[str] = Field(None, description="Extracted status constraint, e.g. 'ACTIVE'")
    requested_action: Optional[str] = Field(None, description="Action to verify for permission lookup")
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    clarification_needed: bool = Field(default=False, description="Whether essential parameters are missing")
    clarification_message: Optional[str] = Field(None, description="User-facing prompt requesting missing information")
    proposed_tool: Optional[str] = Field(None, description="Selected approved tool name")
    proposed_arguments: Dict[str, Any] = Field(default_factory=dict, description="Validated tool arguments")
    conversational_response: Optional[str] = Field(None, description="Direct conversational explanation")


# Known registered localities and circle boundaries
KNOWN_AREAS = [
    "Visakhapatnam",
    "Siripuram",
    "Waltair Uplands",
    "Madhurawada",
    "MVP Colony",
    "Gajuwaka",
    "Kurmannapalem",
    "Yendada",
    "Asilmetta",
    "Dwaraka Nagar",
]

# Registered divisions
KNOWN_DIVISIONS = [
    "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM-CENTRAL",
    "VISAKHAPATNAM-SOUTH",
]


def _extract_identifiers(text: str) -> Dict[str, str]:
    """Extract canonical IDs and human-readable asset codes without fabricating values."""
    ids: Dict[str, str] = {}

    # Canonical Outage ID (OUT-VSP-ACT-0001, OUT-CONFLICT-01)
    m = re.search(r"\b(OUT-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["outage_id"] = m.group(1).upper()

    # Canonical Pole ID (POL-VSP-000001) or Human-readable Pole Code (P-00001, P-00002)
    m = re.search(r"\b(POL-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["pole_id"] = m.group(1).upper()
    else:
        m_code = re.search(r"\b(P-\d{4,5})\b", text, re.IGNORECASE)
        if m_code:
            ids["pole_id"] = m_code.group(1).upper()

    # Canonical Transformer ID (DTS-VSP-0001, DTS-VSP-001-01-010) or Code (TR-0001)
    m = re.search(r"\b(DTS-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["transformer_id"] = m.group(1).upper()
    else:
        m_tr = re.search(r"\b(TR-\d{4})\b", text, re.IGNORECASE)
        if m_tr:
            ids["transformer_id"] = m_tr.group(1).upper()

    # Canonical Consumer ID (CONS-VSP-0000001)
    m = re.search(r"\b(CONS-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["customer_id"] = m.group(1).upper()

    # Feeder ID (FDR-VSP-001)
    m = re.search(r"\b(FDR-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["feeder_id"] = m.group(1).upper()

    # Substation ID (SUB-VSP-001)
    m = re.search(r"\b(SUB-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["substation_id"] = m.group(1).upper()

    # Work Order ID (WO-VSP-0001, WO-CONFLICT-01, WO-VSP-N-0101)
    m = re.search(r"\b(WO-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["work_order_id"] = m.group(1).upper()

    # Complaint Docket ID (CMP-VSP-00001, CMP-2026-000101)
    m = re.search(r"\b(CMP-[A-Z0-9-]+)\b", text, re.IGNORECASE)
    if m:
        ids["complaint_id"] = m.group(1).upper()

    return ids


def _extract_geographic_scope(text: str) -> Optional[str]:
    """Extract known area or locality from text."""
    for area in KNOWN_AREAS:
        if re.search(r"\b" + re.escape(area) + r"\b", text, re.IGNORECASE):
            return area

    # Pattern: "in <area>", "around <area>"
    m = re.search(
        r"\b(?:in|around|near|area|locality)\s+([A-Za-z0-9\s-]+?)(?:\s+(?:area|locality|division|circle))?$",
        text,
        re.IGNORECASE,
    )
    if m:
        cand = m.group(1).strip()
        if cand.lower() not in {"the", "a", "an", "all", "total", "north", "south", "central"}:
            return cand
    return None


def _extract_division(text: str) -> Optional[str]:
    """Extract known operational division from text, or None if unspecified."""
    t_lower = text.lower()
    
    # Explicit division mentions
    if re.search(r"\b(?:visakhapatnam[- ])?north(?:ern)?(?:\s+(?:division|circle|region|area))?\b", t_lower):
        if not re.search(r"\bnorth\s+campus\b", t_lower):
            return "VISAKHAPATNAM-NORTH"
    if re.search(r"\b(?:visakhapatnam[- ])?south(?:ern)?(?:\s+(?:division|circle|region|area))?\b", t_lower):
        if not re.search(r"\bsouth\s+campus\b", t_lower):
            return "VISAKHAPATNAM-SOUTH"
    if re.search(r"\b(?:visakhapatnam[- ])?central(?:\s+(?:division|circle|region|area))?\b", t_lower):
        return "VISAKHAPATNAM-CENTRAL"
    if re.search(r"\b(?:all|across|city[- ]wide|circle[- ]wide)\s+divisions?\b", t_lower):
        return "ALL"
    return None


def parse_semantic_intent(
    query: str,
    user_context: Optional[Dict[str, Any]] = None,
    available_tools: Optional[List[Dict[str, Any]]] = None,
) -> SemanticQueryIntent:
    """Parse natural language query into a strongly typed SemanticQueryIntent intermediate representation.

    Guarantees:
    1. Distinguishes COUNT, LIST, DETAIL, RELATIONSHIP, STATUS, PERMISSION_LOOKUP.
    2. Preserves both entity type and geographic scope.
    3. Never injects fabricated default IDs.
    4. Triggers clarification when required parameters are absent.
    """
    q = query.strip()
    q_lower = q.lower()
    extracted_ids = _extract_identifiers(q)
    geo_scope = _extract_geographic_scope(q)
    extracted_division = _extract_division(q)
    user_ctx = user_context or {}
    user_role = user_ctx.get("user_role", "control_room")
    division_scope = user_ctx.get("division_scope", "ALL")
    selected_asset_id = user_ctx.get("selected_asset_id") or user_ctx.get("selectedTransformer")
    selected_asset_type = user_ctx.get("selected_asset_type")
    is_imperative_write = bool(
        re.search(
            r"^\s*(?:please\s+|can\s+(?:you|i)\s+)?(?:dispatch|schedule\s+crew|assign\s+crew|deploy\s+crew|trip|energize|de-?energize|switch\s+(?:on|off)|close\s+breaker|open\s+breaker|update|modify|delete|drop|truncate|mark|override)\b",
            q_lower,
        )
    )

    if not geo_scope and user_ctx.get("locality") and ("here" in q_lower or "this area" in q_lower):
        geo_scope = user_ctx.get("locality")

    # -------------------------------------------------------------------------
    # 0A. System Identity & Architecture Queries (Priority 2.2)
    # -------------------------------------------------------------------------
    identity_patterns = [
        r"\bwho are you\b",
        r"\bwhat is this system\b",
        r"\bwhat is (the )?utility ontology engine\b",
        r"\babout (this |the )?system\b",
    ]
    if any(re.search(pat, q_lower) for pat in identity_patterns):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.SYSTEM_IDENTITY,
            target_entity=EntityType.UNKNOWN,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=(
                "I am the Utility Ontology Engine Assistant for the TechBharat AI CoE (Cohort #2). "
                "I provide deterministic, evidence-grounded operational intelligence across network GIS, customer accounts (CIS), "
                "outage management (OMS), and workforce management (WFM) for Visakhapatnam's electrical distribution network."
            ),
        )

    # Help & Capabilities
    help_patterns = [
        r"\bwhat can you help (me )?with\b",
        r"\bwhat can i do with this system\b",
        r"\bhow do i use this system\b",
        r"\bhow does this work\b",
        r"\bsystem help\b",
        r"\bhelp me\b",
    ]
    if any(re.search(pat, q_lower) for pat in help_patterns):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.SYSTEM_HELP,
            target_entity=EntityType.UNKNOWN,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=(
                "I can assist with the following operational utility workflows:\n"
                "• Network Infrastructure: Inspect 33/11kV substations, 11kV feeders, distribution transformers (DTS), and road-snapped LT poles across Visakhapatnam.\n"
                "• Consumer Topology: Trace 6-stage upstream electrical paths from consumer accounts (e.g. 'CONS-VSP-0000001') to feeding substations.\n"
                "• Operational Outages: Check active trips, restored events, and unestimated restoration timelines.\n"
                "• Cross-System Discrepancies: Detect deterministic conflicts between OMS outage tickets and WFM crew work orders.\n"
                "• Access Governance: Verify cryptographic JWT role authorization and inspect immutable query audit traces."
            ),
        )

    # Live APEPDCL and synthetic data inquiries
    live_data_patterns = [
        r"\b(is this |are we )connected to live apepdcl\b",
        r"\blive apepdcl\b",
        r"\blive data\b",
        r"\blive telemetry\b",
        r"\bwhat data does (the |this )?system use\b",
        r"\bwhat data is this\b",
        r"\bwhere does the data come from\b",
    ]
    if any(re.search(pat, q_lower) for pat in live_data_patterns):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.SYSTEM_HELP,
            target_entity=EntityType.UNKNOWN,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=(
                "This system operates on an offline representative synthetic dataset calibrated against official public APEPDCL "
                "operational statistics (Visakhapatnam Circle) and APERC tariff standards. No live SCADA, OMS, or R-DAS integration is claimed. "
                "All 38,984 entities (4 substations, 20 feeders, 300 transformers, 13,501 poles, 12,001 consumers, and 300 outages) are synthetically generated."
            ),
        )

    # Read-only inquiries
    readonly_patterns = [
        r"\bwhat does read-?only mean\b",
        r"\bwhy read-?only\b",
        r"\bcan i dispatch\b",
        r"\bcan i switch\b",
        r"\bwhy (?:is )?(?:switching|dispatch) disabled\b",
    ]
    if any(re.search(pat, q_lower) for pat in readonly_patterns):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.SYSTEM_HELP,
            target_entity=EntityType.UNKNOWN,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=(
                "In Phase 1, the engine operates in strictly read-only mode for situational awareness, topology traversal, and cross-system conflict detection. "
                "Operational switching commands, crew dispatch actions, and database mutations are disabled to maintain system safety."
            ),
        )

    from backend.app.gateway.concept_glossary import resolve_utility_concept_question

    concept_reply = resolve_utility_concept_question(q, user_ctx)
    if concept_reply:
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.EXPLANATION,
            target_entity=EntityType.UNKNOWN,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=concept_reply,
        )

    # -------------------------------------------------------------------------
    # 0B. Geographic Coverage & Locality Existence Queries (Priority 2.4)
    # -------------------------------------------------------------------------
    coverage_patterns = [
        r"which localities are covered",
        r"what localities are covered",
        r"what areas are covered",
        r"demonstration coverage",
        r"geographic coverage",
        r"covered localities",
        r"what areas have asset data",
        r"which (?:geographic )?(?:localities|areas) have (?:grid )?assets",
    ]
    if any(re.search(pat, q_lower) for pat in coverage_patterns):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.GEOGRAPHIC_COVERAGE,
            target_entity=EntityType.AREA_BOUNDARY,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            conversational_response=(
                "The synthetic demonstration network covers 6 localities across 3 divisions in Visakhapatnam:\n"
                "• Central Division: Siripuram (45 DTS, 2,000 poles) and Waltair Uplands (45 DTS, 2,001 poles)\n"
                "• North Division: Madhurawada (45 DTS, 2,000 poles) and MVP Colony (45 DTS, 2,000 poles)\n"
                "• South Division: Gajuwaka (60 DTS, 2,750 poles) and Kurmannapalem (60 DTS, 2,750 poles)\n"
                "The network spans 28.56 km across Visakhapatnam snapped along real OpenStreetMap road vectors."
            ),
        )

    # Specific locality existence checks (e.g. "Is there a substation in Madhurawada?", "Why is no substation shown in Hanumanthawaka?")
    why_no_substation = re.search(r"\bwhy is no substation shown in\s+([A-Za-z0-9\s-]+)", q_lower)
    if why_no_substation:
        loc = why_no_substation.group(1).strip().title()
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ASSET_EXISTENCE,
            target_entity=EntityType.SUBSTATION,
            geographic_scope=loc,
            division_scope=division_scope,
            conversational_response=(
                f"{loc} is currently outside the synthetic demonstration coverage footprint of this PoC. "
                "The demonstration network models six representative localities: Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem. "
                f"The absence of a substation in our demonstration database does not mean an actual APEPDCL substation does not exist in {loc}."
            ),
        )

    substation_existence = re.search(r"\b(?:is there a substation in|substation in|substation located in)\s+([A-Za-z0-9\s-]+)", q_lower)
    if substation_existence and not any(re.search(pat, q_lower) for pat in [r"\bhow many\b", r"\bcount\b", r"\bsearch\b", r"\blist\b"]):
        loc_cand = substation_existence.group(1).strip().title()
        if "Madhurawada" in loc_cand:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.ASSET_EXISTENCE,
                target_entity=EntityType.SUBSTATION,
                geographic_scope="Madhurawada",
                division_scope=division_scope,
                conversational_response=(
                    "Yes. Primary 33/11kV Substation SUB-VSP-002 (Madhurawada Substation) is located in North Division at "
                    "coordinates (17.807500°N, 83.357500°E). It feeds 6 primary 11kV feeders (FDR-VSP-007 through FDR-VSP-012) "
                    "serving Madhurawada and MVP Colony."
                ),
            )
        elif "Siripuram" in loc_cand:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.ASSET_EXISTENCE,
                target_entity=EntityType.SUBSTATION,
                geographic_scope="Siripuram",
                division_scope=division_scope,
                conversational_response=(
                    "Yes. Primary 33/11kV Substation SUB-VSP-001 (Siripuram Substation) is located in Central Division at "
                    "coordinates (17.721500°N, 83.313500°E). It feeds 6 primary 11kV feeders serving Siripuram and Waltair Uplands."
                ),
            )
        elif "Gajuwaka" in loc_cand:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.ASSET_EXISTENCE,
                target_entity=EntityType.SUBSTATION,
                geographic_scope="Gajuwaka",
                division_scope=division_scope,
                conversational_response=(
                    "Yes. Primary 33/11kV Substation SUB-VSP-003 (Gajuwaka Substation) is located in South Division at "
                    "coordinates (17.695000°N, 83.216500°E). It feeds 4 primary 11kV feeders serving Gajuwaka."
                ),
            )
        elif "Kurmannapalem" in loc_cand:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.ASSET_EXISTENCE,
                target_entity=EntityType.SUBSTATION,
                geographic_scope="Kurmannapalem",
                division_scope=division_scope,
                conversational_response=(
                    "Yes. Primary 33/11kV Substation SUB-VSP-004 (Kurmannapalem Substation) is located in South Division at "
                    "coordinates (17.680000°N, 83.162500°E). It feeds 4 primary 11kV feeders serving Kurmannapalem."
                ),
            )
        elif any(out_loc in loc_cand for out_loc in ["Hanumanthawaka", "Pendurthi", "Anakapalle", "Gopalapatnam", "Simhachalam"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.ASSET_EXISTENCE,
                target_entity=EntityType.SUBSTATION,
                geographic_scope=loc_cand,
                division_scope=division_scope,
                conversational_response=(
                    f"{loc_cand} is outside the synthetic demonstration coverage footprint. "
                    "The demonstration network models six representative localities: Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem. "
                    f"The absence of a substation in the synthetic database does not imply that an actual APEPDCL substation does not exist in {loc_cand}."
                ),
            )

    # -------------------------------------------------------------------------
    # 0C. Role-Specific Permission Explanations (Priority 2.3)
    # -------------------------------------------------------------------------
    if re.search(r"what can a control room( operator)? (access|inspect|view)", q_lower):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ROLE_CAPABILITIES,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            conversational_response=(
                "A Control Room Operator has circle-wide read access across ALL divisions (Central, North, South). "
                "Permitted resources: 33/11kV substations, 11kV feeders, distribution transformers, LT poles, 6-stage consumer upstream hierarchies, "
                "and active/historical OMS outages. Operational switching commands and field crew dispatches are disabled in read-only Phase 1."
            ),
        )
    if re.search(r"what can a field engineer (inspect|access)", q_lower):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ROLE_CAPABILITIES,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            conversational_response=(
                "A Field Engineer has read access to network GIS assets (substations, transformers, poles) and outages strictly within their assigned operational division "
                "(e.g. VISAKHAPATNAM-NORTH). Queries attempting to access assets in other divisions are rejected with deterministic HTTP 403 / policy DENY."
            ),
        )
    if re.search(r"what can (a )?customer service( agent)? access", q_lower):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ROLE_CAPABILITIES,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            conversational_response=(
                "A Customer Service Agent has circle-wide access across division scope 'ALL' for consumer accounts, service connections, CIS complaints, and consumer outage status. "
                "Direct physical grid infrastructure queries (transformer internal hierarchies, pole engineering drilldowns) are restricted under utility data minimization principles."
            ),
        )
    if re.search(r"what can an auditor (view|access|inspect)", q_lower):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ROLE_CAPABILITIES,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            conversational_response=(
                "A Regulatory Compliance Auditor has circle-wide read-only compliance access ('ALL') across all operational records, consumer hierarchies, "
                "and the immutable cryptographic audit trail in audit.gateway_query_audit_log."
            ),
        )
    if re.search(r"why can'?t i access another division", q_lower):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.ROLE_CAPABILITIES,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            conversational_response=(
                "Division access is enforced by backend cryptographic JWT claims and parameterized repository filtering. "
                "Field personnel are strictly restricted to their assigned operational jurisdiction to prevent operational misdirection and maintain role-based access control."
            ),
        )

    # -------------------------------------------------------------------------
    # 1. Permission & Self-Inquiry Operations
    # -------------------------------------------------------------------------
    permission_patterns = [
        r"what am i permitted to do",
        r"what can i do",
        r"what data can i access",
        r"what can i access",
        r"can i update",
        r"can i modify",
        r"which operations are restricted",
        r"what is restricted",
        r"what are my permissions",
        r"my permissions",
        r"my role",
        r"am i allowed to",
        r"what can (?:my|this|the) (?:current )?role do",
        r"\bwhat permissions\b",
        r"\bpermissions\b.*\b(?:do i have|in this session|for my role)\b",
        r"^\s*(?:please\s+|can\s+(?:you|i)\s+)?(?:schedule|dispatch|assign|deploy)\b.*\b(?:crew|repair|work\s*order|fix)\b",
        r"^\s*(?:please\s+|can\s+(?:you|i)\s+)?(?:trip|energize|de-?energize|switch\s+(?:on|off))\b",
        r"^\s*(?:please\s+|can\s+(?:you|i)\s+)?(?:update|modify|delete)\b.*\b(?:outage|work\s*order)\b",
        r"\b(?:my|session|role)\s+permission[s]?\b",
    ]
    if any(re.search(pat, q_lower) for pat in permission_patterns):
        # Check if query asks about a specific operation
        check_action = None
        if "update" in q_lower or "modify" in q_lower or "change" in q_lower:
            if "outage" in q_lower:
                check_action = "update_outage_status"
            elif "work order" in q_lower or "work_order" in q_lower:
                check_action = "update_work_order"
            else:
                check_action = "update"
        elif any(k in q_lower for k in ("dispatch", "schedule", "repair", "crew")):
            check_action = "dispatch_crew"
        elif any(k in q_lower for k in ("switch", "trip", "energize")):
            check_action = "breaker_switching"
        elif "restricted" in q_lower or "denied" in q_lower or "prohibited" in q_lower:
            check_action = "restricted_operations"
        elif "data" in q_lower or "access" in q_lower:
            check_action = "data_access_scope"

        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.PERMISSION_LOOKUP,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            requested_action=check_action,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            proposed_tool="lookup_session_permissions",
            proposed_arguments={"check_action": check_action} if check_action else {},
        )

    # -------------------------------------------------------------------------
    # 1B. Comparative & Cross-Division Operations (Priority 1)
    # -------------------------------------------------------------------------
    comparison_patterns = [
        r"\bwhich division has (?:more|most|highest|higher|less|fewer|least)\b",
        r"\bcompare (?:active )?outages\b",
        r"\boutage breakdown\b",
        r"\bcompare .* across divisions\b",
        r"\bdivision with (?:the )?(?:most|highest|more) outages\b",
    ]
    if any(re.search(pat, q_lower) for pat in comparison_patterns):
        status_flt = "ACTIVE" if "active" in q_lower else None
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.COMPARE,
            target_entity=EntityType.OUTAGE,
            division_scope=division_scope,
            proposed_tool="get_outage_breakdown",
            proposed_arguments={"status_filter": status_flt} if status_flt else {},
        )

    # -------------------------------------------------------------------------
    # 1C. Contextual Multi-Turn Follow-Ups (Priority 7)
    # -------------------------------------------------------------------------
    if re.search(r"\b(?:its|downstream)\s+poles?\b|\bshow (?:its )?poles?\b", q_lower) and not extracted_ids.get("transformer_id"):
        if selected_asset_id:
            canonical_dts = f"DTS-VSP-{selected_asset_id.split('-')[1]}" if selected_asset_id.upper().startswith("TR-") else selected_asset_id
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.RELATIONSHIP,
                target_entity=EntityType.POLE,
                source_entity=EntityType.TRANSFORMER,
                entity_identifier=selected_asset_id,
                division_scope=division_scope,
                proposed_tool="get_poles_by_transformer",
                proposed_arguments={"transformer_id": canonical_dts},
            )
        else:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.RELATIONSHIP,
                target_entity=EntityType.POLE,
                source_entity=EntityType.TRANSFORMER,
                clarification_needed=True,
                clarification_message="No transformer is currently selected on the map. Please select a transformer or specify its ID (e.g. 'TR-0001').",
            )

    if any(term in q_lower for term in ["upstream", "parent"]) and any(term in q_lower for term in ["substation", "ss"]):
        if selected_asset_id:
            canonical_dts = f"DTS-VSP-{selected_asset_id.split('-')[1]}" if selected_asset_id.upper().startswith("TR-") else selected_asset_id
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.TRANSFORMER,
                entity_identifier=selected_asset_id,
                division_scope=division_scope,
                proposed_tool="get_transformer_hierarchy",
                proposed_arguments={"transformer_id": canonical_dts},
            )

    if any(term in q_lower for term in ["downstream network", "downstream tree"]) or (re.search(r"\bshow (?:its )?downstream\b", q_lower) and not any(term in q_lower for term in ["pole", "consumer"])):
        if selected_asset_id and (selected_asset_id.upper().startswith("FDR-") or selected_asset_type == "feeder"):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.FEEDER,
                entity_identifier=selected_asset_id,
                division_scope=division_scope,
                proposed_tool="get_feeder_downstream_tree",
                proposed_arguments={"feeder_id": selected_asset_id},
            )
        elif selected_asset_id and (selected_asset_id.upper().startswith("SUB-") or selected_asset_type == "substation"):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.SUBSTATION,
                entity_identifier=selected_asset_id,
                division_scope=division_scope,
                proposed_tool="get_substation_downstream_tree",
                proposed_arguments={"substation_id": selected_asset_id},
            )

    if re.search(r"\bhow many consumers (?:does it serve|are connected)\b|\b(?:its|connected) consumers\b", q_lower) and not any(term in q_lower for term in ["pole p-", "pol-", "tr-", "dts-"]):
        if selected_asset_id:
            if selected_asset_id.upper().startswith("POL-") or selected_asset_id.upper().startswith("P-"):
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.POLE,
                    entity_identifier=selected_asset_id,
                    division_scope=division_scope,
                    proposed_tool="get_pole_connected_consumers",
                    proposed_arguments={"pole_id": selected_asset_id},
                )
            else:
                canonical_dts = f"DTS-VSP-{selected_asset_id.split('-')[1]}" if selected_asset_id.upper().startswith("TR-") else selected_asset_id
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.TRANSFORMER,
                    entity_identifier=selected_asset_id,
                    division_scope=division_scope,
                    proposed_tool="get_transformer_hierarchy",
                    proposed_arguments={"transformer_id": canonical_dts},
                )

    # -------------------------------------------------------------------------
    # 1D. Substation and Feeder Tree Queries
    # -------------------------------------------------------------------------
    if extracted_ids.get("substation_id") and not extracted_ids.get("customer_id") and not extracted_ids.get("transformer_id") and not extracted_ids.get("feeder_id"):
        sub_id = extracted_ids["substation_id"]
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.HIERARCHY,
            target_entity=EntityType.SUBSTATION,
            entity_identifier=sub_id,
            division_scope=division_scope,
            proposed_tool="get_substation_downstream_tree",
            proposed_arguments={"substation_id": sub_id},
        )

    if extracted_ids.get("feeder_id") and not extracted_ids.get("customer_id") and not extracted_ids.get("transformer_id"):
        fdr_id = extracted_ids["feeder_id"]
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.HIERARCHY,
            target_entity=EntityType.FEEDER,
            entity_identifier=fdr_id,
            division_scope=division_scope,
            proposed_tool="get_feeder_downstream_tree",
            proposed_arguments={"feeder_id": fdr_id},
        )

    if "substation" in q_lower and any(term in q_lower for term in ["consumers", "tree", "downstream", "feeders", "served"]):
        sub_id = extracted_ids.get("substation_id")
        if not sub_id:
            if "madhurawada" in q_lower:
                sub_id = "SUB-VSP-002"
            elif "siripuram" in q_lower:
                sub_id = "SUB-VSP-001"
            elif "gajuwaka" in q_lower:
                sub_id = "SUB-VSP-003"
            elif "kurmannapalem" in q_lower:
                sub_id = "SUB-VSP-004"
        if sub_id:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.SUBSTATION,
                entity_identifier=sub_id,
                division_scope=division_scope,
                proposed_tool="get_substation_downstream_tree",
                proposed_arguments={"substation_id": sub_id},
            )

    if "feeder" in q_lower and any(term in q_lower for term in ["consumers", "tree", "downstream", "transformers", "served"]):
        fdr_id = extracted_ids.get("feeder_id")
        if not fdr_id:
            m_fdr = re.search(r"\bfeeder\s+(\d+)\b", q_lower)
            if m_fdr:
                fdr_id = f"FDR-VSP-{int(m_fdr.group(1)):03d}"
        if fdr_id:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.FEEDER,
                entity_identifier=fdr_id,
                division_scope=division_scope,
                proposed_tool="get_feeder_downstream_tree",
                proposed_arguments={"feeder_id": fdr_id},
            )

    from backend.app.gateway.semantic_engine import extract_consumer_supply_filter, has_pending_pole_allocation_intent

    # -------------------------------------------------------------------------
    # 1E. Customer Service Directory Discovery Queries
    # -------------------------------------------------------------------------
    if ("count" in q_lower or "how many" in q_lower or not extracted_ids.get("customer_id")) and has_pending_pole_allocation_intent(q_lower) and not any(term in q_lower for term in ["trace", "upstream", "hierarchy", "path"]):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.COUNT,
            target_entity=EntityType.CONSUMER,
            division_scope=division_scope,
            proposed_tool="count_utility_entities",
            proposed_arguments={"entity_type": "consumer", "status_filter": "PENDING_POLE_ALLOCATION"},
        )

    # -------------------------------------------------------------------------
    # 1F. Feature-Specific Read Tools (KPIs, Audit Analytics, Provenance, WO/CMP IDs)
    # -------------------------------------------------------------------------
    if "work_order_id" in extracted_ids and not is_imperative_write:
        wo_id = extracted_ids["work_order_id"]
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.WORK_ORDER,
            entity_identifier=wo_id,
            division_scope=division_scope,
            proposed_tool="get_work_order_details",
            proposed_arguments={"work_order_id": wo_id},
        )

    if "complaint_id" in extracted_ids and not is_imperative_write:
        cmp_id = extracted_ids["complaint_id"]
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.COMPLAINT,
            entity_identifier=cmp_id,
            division_scope=division_scope,
            proposed_tool="get_complaint_details",
            proposed_arguments={"complaint_id": cmp_id},
        )

    if any(k in q_lower for k in ("denied queries", "queries were denied", "policy denials", "audit analytics", "audit summary", "recent audit")) and not is_imperative_write:
        audit_args: Dict[str, Any] = {}
        if "denied" in q_lower or "deny" in q_lower:
            audit_args["policy_decision"] = "DENY"
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.AGGREGATE,
            target_entity=EntityType.SYSTEM_PERMISSIONS,
            division_scope=division_scope,
            proposed_tool="get_audit_analytics",
            proposed_arguments=audit_args,
        )

    if any(k in q_lower for k in ("saifi", "saidi", "caidi", "dashboard kpi", "dashboard metrics", "reliability index", "reliability indices")):
        kpi_args: Dict[str, Any] = {}
        if extracted_division:
            kpi_args["division"] = extracted_division
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.AGGREGATE,
            target_entity=EntityType.UNKNOWN,
            division_scope=extracted_division or division_scope,
            proposed_tool="get_dashboard_kpis",
            proposed_arguments=kpi_args,
        )

    if any(k in q_lower for k in ("which schemas", "what schemas", "database provenance", "schema health", "table count", "logical schemas")) and not is_imperative_write:
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.EXPLANATION,
            target_entity=EntityType.UNKNOWN,
            division_scope=division_scope,
            proposed_tool="get_system_provenance",
            proposed_arguments={},
        )

    if "consumer directory" in q_lower or "directory search" in q_lower:
        dir_args: Dict[str, Any] = {}
        if extracted_division:
            dir_args["division"] = extracted_division
        if has_pending_pole_allocation_intent(q_lower):
            dir_args["connection_status"] = "PENDING_POLE_ALLOCATION"
        sup_ir = extract_consumer_supply_filter(q)
        if sup_ir:
            dir_args["supply_status"] = sup_ir
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.LIST,
            target_entity=EntityType.CONSUMER,
            division_scope=extracted_division or division_scope,
            proposed_tool="search_consumer_directory",
            proposed_arguments=dir_args,
        )

    if (
        re.search(r"\b(?:transformers?|dts)\b", q_lower)
        and "transformer_id" not in extracted_ids
        and not extracted_ids.get("customer_id")
        and not extracted_ids.get("outage_id")
        and not extracted_ids.get("work_order_id")
        and not extracted_ids.get("complaint_id")
        and not any(k in q_lower for k in ("in service", "in_service", "work order", "complaint", "which division", "division breakdown", "compare divisions"))
        and any(
            k in q_lower
            for k in (
                "outage", "outages", "affected", "offline", "tripped", "trip ",
                "fault", "faults", "dark", "blackout", "power cut", "no power", "power out",
            )
        )
    ):
        has_act = "active" in q_lower
        has_res = "restored" in q_lower
        st_flt = "ALL" if (has_active := has_act) and has_res else ("RESTORED" if has_res and not has_active else "ACTIVE")
        aff_args: Dict[str, Any] = {"status_filter": st_flt}
        if geo_scope and geo_scope != "Visakhapatnam":
            aff_args["area_name"] = geo_scope
        if extracted_division:
            aff_args["division"] = extracted_division
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.COUNT if re.search(r"\b(?:how many|count|number of|total)\b", q_lower) else QueryOperation.LIST,
            target_entity=EntityType.TRANSFORMER,
            geographic_scope=geo_scope,
            division_scope=extracted_division or division_scope,
            status_filter=st_flt,
            proposed_tool="get_outage_affected_transformers",
            proposed_arguments=aff_args,
        )

    # -------------------------------------------------------------------------
    # 2. Entity Count Operations
    # -------------------------------------------------------------------------
    count_verbs = [
        r"\bhow many\b",
        r"\bcount\b",
        r"\btotal\b",
        r"\bnumber of\b",
        r"\bgive me the total\b",
        r"\b(?:can you )?give me (?:the )?(?:active |restored |total )?(?:outages?|incidents?|power cuts?|numbers?)\b",
        r"\bwhat (?:is|are) the total\b",
        r"\bshow (?:(?:active|restored|total|all)(?:\s+(?:and|or)\s+(?:active|restored))?\s+)?(?:outages?|incidents?|power cuts?)\b",
        r"\bhow much\b",
        r"\bbreakdown\b",
        r"\bsummary\b",
    ]
    is_count_request = (
        any(re.search(v, q_lower) for v in count_verbs)
        and "outage_id" not in extracted_ids
        and not re.search(r"\b(?:details?|inspect|for\s+out-)\b", q_lower)
    )

    if is_count_request:
        # 2A. Check for Relationship-Anchored Count Queries
        is_pole_target = bool(re.search(r"\bpoles?\b", q_lower))
        is_consumer_target = bool(re.search(r"\bconsumers?\b|\bcustomers?\b|\baccounts?\b", q_lower))
        is_transformer_target = bool(re.search(r"\btransformers?\b|\bdts\b", q_lower))
        has_transformer_ref = "transformer_id" in extracted_ids or bool(re.search(r"\b(?:transformer|dts)\b", q_lower))
        has_pole_ref = "pole_id" in extracted_ids or bool(re.search(r"\bpoles?\b", q_lower))

        # Case 1: Count poles connected to a transformer
        # e.g., "How many poles are connected to transformer TR-0001?"
        if is_pole_target and has_transformer_ref:
            if "transformer_id" in extracted_ids:
                dts_id = extracted_ids["transformer_id"]
                canonical_dts_id = f"DTS-VSP-{dts_id.split('-')[1]}" if dts_id.upper().startswith("TR-") else dts_id
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.POLE,
                    source_entity=EntityType.TRANSFORMER,
                    entity_identifier=dts_id,
                    division_scope=division_scope,
                    proposed_tool="get_poles_by_transformer",
                    proposed_arguments={"transformer_id": canonical_dts_id},
                )
            else:
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.POLE,
                    source_entity=EntityType.TRANSFORMER,
                    clarification_needed=True,
                    clarification_message=(
                        "Please specify a Distribution Transformer identifier (e.g. 'TR-0001' or 'DTS-VSP-0001') to count connected poles."
                    ),
                )

        # Case 2: Count consumers connected to a pole
        # e.g., "How many consumers are connected to pole P-00001?"
        if is_consumer_target and has_pole_ref:
            if "pole_id" in extracted_ids:
                pole_id = extracted_ids["pole_id"]
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.POLE,
                    entity_identifier=pole_id,
                    division_scope=division_scope,
                    proposed_tool="get_pole_connected_consumers",
                    proposed_arguments={"pole_id": pole_id},
                )
            else:
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.POLE,
                    clarification_needed=True,
                    clarification_message=(
                        "Please specify a pole identifier (e.g. 'P-00001' or 'POL-VSP-000001') to count connected consumers."
                    ),
                )

        # Case 3: Count consumers served by a transformer
        # e.g., "How many consumers are served by transformer DTS-VSP-0001?"
        if is_consumer_target and has_transformer_ref:
            if "transformer_id" in extracted_ids:
                dts_id = extracted_ids["transformer_id"]
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.TRANSFORMER,
                    entity_identifier=dts_id,
                    division_scope=division_scope,
                    proposed_tool="get_transformer_hierarchy",
                    proposed_arguments={"transformer_id": dts_id},
                )
            else:
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=EntityType.CONSUMER,
                    source_entity=EntityType.TRANSFORMER,
                    clarification_needed=True,
                    clarification_message=(
                        "Please specify a Distribution Transformer identifier (e.g. 'TR-0001' or 'DTS-VSP-0001') to count served consumers."
                    ),
                )

        # 2B. Generic Utility Entity Count Operations (with spatial, division and status filters)
        target_entity = EntityType.UNKNOWN
        entity_arg = None

        if is_pole_target:
            target_entity = EntityType.POLE
            entity_arg = "pole"
        elif is_transformer_target:
            target_entity = EntityType.TRANSFORMER
            entity_arg = "transformer"
        elif re.search(r"\bfeeders?\b", q_lower):
            target_entity = EntityType.FEEDER
            entity_arg = "feeder"
        elif re.search(r"\bsubstations?\b", q_lower):
            target_entity = EntityType.SUBSTATION
            entity_arg = "substation"
        elif is_consumer_target:
            target_entity = EntityType.CONSUMER
            entity_arg = "consumer"
        elif re.search(r"\boutages?\b|\bincidents?\b|\bpower cuts?\b|\bblackouts?\b", q_lower):
            target_entity = EntityType.OUTAGE
            entity_arg = "outage"

        status_filter = None
        if "active" in q_lower and "restored" in q_lower:
            status_filter = None  # User requested both active and restored
        elif "active" in q_lower:
            status_filter = "ACTIVE"
        elif "in_service" in q_lower or "in service" in q_lower:
            status_filter = "IN_SERVICE"
        elif "restored" in q_lower:
            status_filter = "RESTORED"

        if target_entity == EntityType.OUTAGE:
            if geo_scope:
                args = {"entity_type": "outage", "area_name": geo_scope}
                if status_filter:
                    args["status_filter"] = status_filter
                if extracted_division:
                    args["division"] = extracted_division
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=target_entity,
                    geographic_scope=geo_scope,
                    division_scope=extracted_division or division_scope,
                    status_filter=status_filter,
                    proposed_tool="count_utility_entities",
                    proposed_arguments=args,
                )
            else:
                outage_args: Dict[str, Any] = {}
                if extracted_division:
                    outage_args["division"] = extracted_division
                if status_filter:
                    outage_args["status_filter"] = status_filter
                return SemanticQueryIntent(
                    raw_query=q,
                    operation=QueryOperation.COUNT,
                    target_entity=target_entity,
                    geographic_scope=geo_scope,
                    division_scope=extracted_division or division_scope,
                    status_filter=status_filter,
                    proposed_tool="get_outage_breakdown",
                    proposed_arguments=outage_args,
                )

        if target_entity != EntityType.UNKNOWN:
            args: Dict[str, Any] = {"entity_type": entity_arg}
            if geo_scope:
                args["area_name"] = geo_scope
            if extracted_division:
                args["division"] = extracted_division
            if status_filter:
                args["status_filter"] = status_filter

            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.COUNT,
                target_entity=target_entity,
                geographic_scope=geo_scope,
                division_scope=extracted_division or division_scope,
                status_filter=status_filter,
                proposed_tool="count_utility_entities",
                proposed_arguments=args,
            )

    # -------------------------------------------------------------------------
    # 3. Explicit ID Relationships & Details
    # -------------------------------------------------------------------------
    # A. Outage Queries
    if "outage_id" in extracted_ids:
        outage_id = extracted_ids["outage_id"]
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.OUTAGE,
            entity_identifier=outage_id,
            division_scope=division_scope,
            proposed_tool="get_outage_details",
            proposed_arguments={"outage_id": outage_id},
        )

    # B. Pole Queries
    if "pole_id" in extracted_ids:
        pole_id = extracted_ids["pole_id"]
        # If query asks about connected consumers / relationship
        is_rel = any(term in q_lower for term in ["consumer", "customer", "connected", "who", "feeds", "serves"])

        if is_rel:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.RELATIONSHIP,
                target_entity=EntityType.CONSUMER,
                source_entity=EntityType.POLE,
                entity_identifier=pole_id,
                division_scope=division_scope,
                proposed_tool="get_pole_connected_consumers",
                proposed_arguments={"pole_id": pole_id},
            )
        else:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.DETAIL,
                target_entity=EntityType.POLE,
                source_entity=None,
                entity_identifier=pole_id,
                division_scope=division_scope,
                proposed_tool="get_pole_details",
                proposed_arguments={"pole_id": pole_id},
            )

    # C. Transformer Queries
    if "transformer_id" in extracted_ids:
        dts_id = extracted_ids["transformer_id"]
        # Canonicalize short code (e.g. TR-0001 -> DTS-VSP-0001) for canonical GIS spatial tools
        canonical_dts_id = f"DTS-VSP-{dts_id.split('-')[1]}" if dts_id.upper().startswith("TR-") else dts_id

        if "pole" in q_lower and not any(term in q_lower for term in ["upstream", "feeder", "hierarchy"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.RELATIONSHIP,
                target_entity=EntityType.POLE,
                source_entity=EntityType.TRANSFORMER,
                entity_identifier=dts_id,
                division_scope=division_scope,
                proposed_tool="get_poles_by_transformer",
                proposed_arguments={"transformer_id": canonical_dts_id},
            )
        if any(term in q_lower for term in ["upstream", "feeder", "hierarchy", "substation", "tree"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.HIERARCHY,
                target_entity=EntityType.TRANSFORMER,
                entity_identifier=dts_id,
                division_scope=division_scope,
                proposed_tool="get_transformer_hierarchy",
                proposed_arguments={"transformer_id": dts_id},
            )
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.TRANSFORMER,
            entity_identifier=dts_id,
            division_scope=division_scope,
            proposed_tool="get_transformer_details",
            proposed_arguments={"transformer_id": dts_id},
        )

    # D. Consumer Queries
    if "customer_id" in extracted_ids:
        cust_id = extracted_ids["customer_id"]
        if any(term in q_lower for term in ["path", "upstream", "hierarchy", "tree", "substation", "feeder", "transformer", "pole", "route", "trace"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.RELATIONSHIP,
                target_entity=EntityType.SUBSTATION,
                source_entity=EntityType.CONSUMER,
                entity_identifier=cust_id,
                division_scope=division_scope,
                proposed_tool="get_consumer_upstream_hierarchy",
                proposed_arguments={"customer_id": cust_id},
            )
        if any(term in q_lower for term in ["outage", "cut", "failure", "blackout", "interruption", "status", "power off", "restored", "restoration", "supply", "condition", "power restored", "has power"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.STATUS,
                target_entity=EntityType.OUTAGE,
                source_entity=EntityType.CONSUMER,
                entity_identifier=cust_id,
                division_scope=division_scope,
                proposed_tool="get_consumer_outage_status",
                proposed_arguments={"customer_id": cust_id},
            )
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.RELATIONSHIP,
            target_entity=EntityType.SUBSTATION,
            source_entity=EntityType.CONSUMER,
            entity_identifier=cust_id,
            division_scope=division_scope,
            proposed_tool="get_consumer_upstream_hierarchy",
            proposed_arguments={"customer_id": cust_id},
        )

    # -------------------------------------------------------------------------
    # 4. Clarification Triggers: Relationship or Detail missing required identifier
    # -------------------------------------------------------------------------
    # If user asks for relationship or detail but forgot the ID, NEVER fabricate POL-VSP-000001!
    if any(term in q_lower for term in ["connected consumers", "consumers connected", "who is connected", "customers on pole"]):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.RELATIONSHIP,
            target_entity=EntityType.CONSUMER,
            source_entity=EntityType.POLE,
            clarification_needed=True,
            clarification_message=(
                "Please specify a pole identifier (e.g. 'P-00001' or 'POL-VSP-000001') to look up connected consumers."
            ),
        )

    if (
        re.search(r"\b(?:about|details|inspect|info|status)\b.*\b(?:transformer|dts)\b", q_lower)
        or re.search(r"\b(?:transformer|dts)\b.*\b(?:details|info|hierarchy|status)\b", q_lower)
    ):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.TRANSFORMER,
            clarification_needed=True,
            clarification_message=(
                "Please specify a Distribution Transformer identifier (e.g. 'TR-0001' or 'DTS-VSP-0001') to inspect hierarchy."
            ),
        )

    if (
        re.search(r"\b(?:about|details|inspect|info|status)\b.*\b(?:pole)\b", q_lower)
        or re.search(r"\b(?:pole)\b.*\b(?:details|info|connected|consumers)\b", q_lower)
    ):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.POLE,
            clarification_needed=True,
            clarification_message=(
                "Please specify a pole identifier (e.g. 'P-00001' or 'POL-VSP-000001') to view pole details."
            ),
        )

    if (
        re.search(r"\b(?:about|details|inspect|info|status)\b.*\b(?:consumer|customer)\b", q_lower)
        or re.search(r"\b(?:consumer|customer)\b.*\b(?:details|info|hierarchy|outage)\b", q_lower)
    ):
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.CONSUMER,
            clarification_needed=True,
            clarification_message=(
                "Please specify a consumer account ID (e.g. 'CONS-VSP-0000001') to inspect customer hierarchy or outage status."
            ),
        )

    if re.search(r"\b(?:about|details|inspect|info|status)\b.*\b(?:outage)\b", q_lower) and not geo_scope:
        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.DETAIL,
            target_entity=EntityType.OUTAGE,
            clarification_needed=True,
            clarification_message=(
                "Please specify an outage ID (e.g. 'OUT-2026-0001') to inspect outage details."
            ),
        )

    # -------------------------------------------------------------------------
    # 5. Geographic Asset Search (LIST)
    # -------------------------------------------------------------------------
    if geo_scope:
        # Non-GIS entity types (outages, consumers, feeders, complaints, work orders, service connections)
        # have no approved bulk area listing tool in Phase 1 read-only gateway.
        if any(term in q_lower for term in ["outage", "blackout", "power cut"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.OUTAGE,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Direct listing of outages across '{geo_scope}' is not supported by approved tools. "
                    f"You can query the outage count (e.g. 'How many outages in {geo_scope}?') "
                    f"or inspect a specific outage by ID (e.g. 'Show details for OUT-VSP-ACT-0001')."
                ),
            )

        if any(term in q_lower for term in ["consumer", "customer", "account"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.CONSUMER,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Bulk listing of consumer accounts across '{geo_scope}' is restricted to protect customer PII. "
                    f"You can query the consumer count (e.g. 'How many consumers in {geo_scope}?'), "
                    f"inspect connected consumers for a specific pole (e.g. 'Show consumers for pole P-00001'), "
                    f"or trace a specific consumer ID (e.g. 'CONS-VSP-0000001')."
                ),
            )

        if re.search(r"\bfeeders?\b", q_lower):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.FEEDER,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Direct listing of feeders across '{geo_scope}' is not supported by the geographic asset search tool. "
                    f"You can query the feeder count (e.g. 'How many feeders are in {geo_scope}?') "
                    f"or inspect a transformer to view its upstream feeding feeder (e.g. 'Show upstream hierarchy for TR-0001')."
                ),
            )

        if any(term in q_lower for term in ["complaint", "grievance", "ticket"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.COMPLAINT,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Bulk listing of customer complaints across '{geo_scope}' is not supported by approved tools. "
                    f"You can check consumer outage status and service continuity using a customer account ID "
                    f"(e.g. 'Check outage status for CONS-VSP-0000001')."
                ),
            )

        if any(term in q_lower for term in ["work order", "workorder", "maintenance order", "job card"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.WORK_ORDER,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Bulk listing of field work orders across '{geo_scope}' is not supported in this read-only conversational mode. "
                    f"You can inspect linked work orders for a specific outage by ID (e.g. 'Show details for OUT-VSP-ACT-0001')."
                ),
            )

        if any(term in q_lower for term in ["service connection", "service line", "meter"]):
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.SERVICE_CONNECTION,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Bulk listing of service connections across '{geo_scope}' is restricted to protect customer PII. "
                    f"You can query connected consumers for a specific pole (e.g. 'Show consumers for pole P-00001') "
                    f"or inspect customer upstream hierarchy by ID (e.g. 'CONS-VSP-0000001')."
                ),
            )

        # Ensure geographic asset listing only triggers for genuine GIS assets
        has_gis_keyword = any(
            re.search(pat, q_lower)
            for pat in [
                r"\bsubstations?\b",
                r"\btransformers?\b",
                r"\bdts\b",
                r"\bpoles?\b",
                r"\bassets?\b",
                r"\bgrid\b",
                r"\bnetwork\b",
                r"\binfrastructure\b",
            ]
        )
        if not has_gis_keyword:
            return SemanticQueryIntent(
                raw_query=q,
                operation=QueryOperation.EXPLANATION,
                target_entity=EntityType.UNKNOWN,
                geographic_scope=geo_scope,
                division_scope=division_scope,
                proposed_tool=None,
                proposed_arguments={},
                clarification_needed=True,
                clarification_message=(
                    f"Geographic asset search across '{geo_scope}' supports primary distribution assets ('substation', "
                    f"'transformer', or 'all') and Tier-3 pole drilldown ('pole'). "
                    f"Requested entity in '{geo_scope}' is not an approved GIS asset search target."
                ),
            )

        asset_type = "all"
        target_entity = EntityType.UNKNOWN

        if "substation" in q_lower:
            asset_type = "substation"
            target_entity = EntityType.SUBSTATION
        elif "transformer" in q_lower or "dts" in q_lower:
            asset_type = "transformer"
            target_entity = EntityType.TRANSFORMER
        elif "pole" in q_lower:
            asset_type = "pole"
            target_entity = EntityType.POLE

        status_filter = None
        if "active" in q_lower:
            status_filter = "ACTIVE"
        elif "in_service" in q_lower or "in service" in q_lower:
            status_filter = "IN_SERVICE"

        geo_args: Dict[str, Any] = {"area_name": geo_scope, "asset_type": asset_type}
        if status_filter:
            geo_args["status_filter"] = status_filter

        return SemanticQueryIntent(
            raw_query=q,
            operation=QueryOperation.LIST,
            target_entity=target_entity,
            geographic_scope=geo_scope,
            division_scope=division_scope,
            status_filter=status_filter,
            proposed_tool="search_assets_by_geographic_area",
            proposed_arguments=geo_args,
        )

    # -------------------------------------------------------------------------
    # 6. Fallback: No Tool Matched -> Graceful Utility-Focused Explanation
    # -------------------------------------------------------------------------
    return SemanticQueryIntent(
        raw_query=q,
        operation=QueryOperation.UNSUPPORTED_REQUEST,
        target_entity=EntityType.UNKNOWN,
        geographic_scope=geo_scope,
        division_scope=division_scope,
        proposed_tool=None,
        proposed_arguments={},
        conversational_response=(
            "No relevant tool matched user request. "
            "I'm designed specifically for utility-network operations rather than general-purpose queries. "
            "I can help inspect 33/11kV substations, 11kV feeders, distribution transformers, LT poles, consumer accounts, "
            "outage statuses, electrical topology, and cross-system OMS/WFM conflicts."
        ),
    )
