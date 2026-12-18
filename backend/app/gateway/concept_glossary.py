"""General read-only utility ontology concept classifier and explainer.

Distinguishes conceptual domain questions (e.g. definitions, component roles,
comparisons, and meta-clarifications like 'I asked about transformer?') from
operational asset, localized counting, topology-trace, and telemetry queries.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class UtilityConcept:
    key: str
    title: str
    aliases: tuple[str, ...]
    definition: str


_CONCEPT_CATALOG: tuple[UtilityConcept, ...] = (
    UtilityConcept(
        key="distribution_transformer",
        title="Distribution Transformer (DTS)",
        aliases=(
            r"\bdistribution\s+transformers?\b",
            r"\btransformers?\b",
            r"\bdts\b",
        ),
        definition=(
            "A Distribution Transformer (DTS) taps a medium-voltage 11kV feeder and steps voltage down "
            "to low-tension (LT) service levels (nominal 415 V 3-phase / 240 V 1-phase) to supply "
            "downstream LT distribution poles and connected consumer premises."
        ),
    ),
    UtilityConcept(
        key="feeder",
        title="11kV Primary Feeder",
        aliases=(
            r"\b11\s*kv\s+(?:primary\s+)?feeders?\b",
            r"\bprimary\s+feeders?\b",
            r"\bfeeders?\b",
        ),
        definition=(
            "An 11kV Primary Feeder is a medium-voltage trunk line originating from a 33/11kV substation "
            "circuit breaker that distributes power along street corridors to multiple distribution transformers (DTS)."
        ),
    ),
    UtilityConcept(
        key="substation",
        title="33/11kV Distribution Substation",
        aliases=(
            r"\bdistribution\s+substations?\b",
            r"\b33/11\s*kv\s+substations?\b",
            r"\bsubstations?\b",
        ),
        definition=(
            "A 33/11kV Distribution Substation steps 33 kV sub-transmission supply down to 11kV across "
            "switching busbars and circuit breakers, serving as the primary upstream source for outgoing 11kV feeders."
        ),
    ),
    UtilityConcept(
        key="pole",
        title="LT Distribution Pole",
        aliases=(
            r"\blt\s+(?:distribution\s+)?poles?\b",
            r"\bdistribution\s+poles?\b",
            r"\bpoles?\b",
        ),
        definition=(
            "An LT Distribution Pole is a street-level support structure (e.g., PSCC or steel tubular) "
            "fed from an upstream distribution transformer, carrying low-tension conductors and consumer service drops."
        ),
    ),
    UtilityConcept(
        key="service_drop",
        title="Service Connection / Drop",
        aliases=(
            r"\bservice\s+connections?\b",
            r"\bservice\s+drops?\b",
        ),
        definition=(
            "A Service Connection (Service Drop) links a consumer's revenue meter to an LT distribution pole. "
            "If no LT pole is assigned yet in GIS, the account remains in Pending Pole Allocation (GAP_PENDING_POLE)."
        ),
    ),
    UtilityConcept(
        key="restoration_guidance",
        title="Outage Restoration Timelines & ETA Disclosure",
        aliases=(
            r"\b(?:how\s+long|restoration\s+time|eta\s+unpublished|when\s+will\s+outages?|remain\s+active|outage\s+is\s+reported)\b",
        ),
        definition=(
            "Restoration time depends on fault type (transient feeder trip vs conductor snap, tree fall, or transformer fuse/equipment failure), "
            "safety isolation checks, site accessibility, and required crew repair work. After an outage is reported, OMS logs the incident and "
            "WFM dispatches a field crew through DISPATCHED -> ON_SITE -> REPAIRING -> COMPLETED. "
            "Phase 1 Disclosure: This read-only synthetic demonstration environment does not publish or synthesize estimated restoration times (ETAs remain Unpublished when OMS restoration_at is null)."
        ),
    ),
    UtilityConcept(
        key="work_order_states",
        title="Field Maintenance & WFM Work Order Statuses",
        aliases=(
            r"\b(?:what\s+does\s+repairing|meaning\s+of\s+repairing|pending\s+work\s+order|work\s+order\s+remain\s+open|transformer\s+fuse\s+replacement)\b",
        ),
        definition=(
            "In WFM, work-order progress tracks dispatch and restoration lifecycle stages: CREATED/ASSIGNED -> EN_ROUTE -> ON_SITE (restoration_status: REPAIRING) -> COMPLETED (POWER_RESTORED). "
            "'REPAIRING' indicates the assigned field crew is actively carrying out physical repairs (such as transformer fuse replacement, jumper re-clamping, or corridor clearing). "
            "A work order remains open until field completion is closed in WFM; if OMS already marks the outage RESTORED while WFM stays ON_SITE, the gateway flags an OMS/WFM discrepancy conflict."
        ),
    ),
    UtilityConcept(
        key="supply_network_faults",
        title="Feeder vs. Transformer Faults & Consumer Supply Conditions",
        aliases=(
            r"\b(?:11\s*kv\s+feeder\s+trips|feeder\s+fault\s+and\s+transformer\s+fault|multiple\s+consumers?\s+lose\s+power|upstream\s+outage\s+detected|disconnected\s+supply\s+condition|how\s+does\s+power\s+reach\s+consumers?|why\s+are\s+distribution\s+transformers\s+required)\b",
        ),
        definition=(
            "Power flows from a 33/11kV Primary Substation -> 11kV Feeder -> Distribution Transformer (DTS, stepping 11kV down to 415V/240V) -> LT Pole -> consumer Service Drop. "
            "A feeder fault or 11kV trip de-energizes every downstream DTS and consumer on that feeder simultaneously, whereas a transformer fault affects only consumers fed via that specific DTS. "
            "In CIS/topology, 'UPSTREAM_OUTAGE_DETECTED' means an active OMS outage exists on the consumer's feeding transformer or feeder, whereas 'DISCONNECTED_DEFAULT' / disconnected supply indicates the service account is inactive/isolated."
        ),
    ),
    UtilityConcept(
        key="governance_audit_concepts",
        title="Governance Statuses (FAILED vs DENIED) & Append-Only Audit Trail",
        aliases=(
            r"\b(?:difference\s+between\s+failed\s+and\s+den(?:y|ied)|difference\s+between\s+den(?:y|ied)\s+and\s+failed|append-only\s+audit\s+trail)\b",
        ),
        definition=(
            "In gateway governance: **DENIED / DENY** is a deliberate PolicyEngine authorization block enforcing RBAC role allowlists, division-scope isolation, or Phase 1 read-only safety rules. "
            "**FAILED** indicates a technical execution, missing-entity lookup, or LLM planner error (including upstream Ollama unavailability; technical failures are tracked separately from RBAC denials). "
            "All parent gateway requests and child tool traces are persisted to an immutable, INSERT-only `audit` PostgreSQL schema."
        ),
    ),
)

# Operational, instance, location, or restricted intent markers that disqualify pure conceptual handling.
_DISQUALIFYING_ID_RX = re.compile(
    r"\b(?:dts|tr|fdr|sub|pol|p|cons|conn|mtr|wo|cmp|out)-[a-z0-9-]+\b"
    r"|(?<![a-z0-9-])0\d{3}\b"
    r"|\b(?:substation|feeder|transformer|pole|consumer|customer|account|work\s*order|complaint|outage|dts|tr|fdr|sub|pol)\s*(?:id\s+|number\s+|code\s+|#)?\d{1,7}\b",
    re.IGNORECASE,
)
_DISQUALIFYING_LOCATION_RX = re.compile(
    r"\b(?:north|south|central|circle|siripuram|waltair(?:\s+uplands)?|madhurawada|mvp(?:\s+colony)?|"
    r"gajuwaka|kurmannapalem|visakhapatnam|vizag|bhimili|bheemunipatnam|yendada|rushikonda|"
    r"hanumanthawaka|nad|anakapalle|pendurthi)\b",
    re.IGNORECASE,
)
_DISQUALIFYING_OPERATIONAL_RX = re.compile(
    r"\b(?:"
    r"how\s+many|count|counts|total|number\s+of|list|"
    r"show\s+(?:me|the|all|active|open|assets?|transformers?|feeders?|substations?|poles?|consumers?|customers?|accounts?|outages?|work\s*orders?|complaints?|audit|map|(?:dts|tr|fdr|sub|pol|p|cons|wo|cmp|out)-)|"
    r"display|find|search|inspect|trace|"
    r"check|status|active|outage|outages|tripped|trip|offline|fault|faults|affected|restored|"
    r"open|crew|work\s*order|complaint|docket|audit|denied|blocked|prevented|"
    r"saifi|saidi|caidi|kpi|schema|tables?|row\s+count|map|plot|coordinates?|gps|"
    r"latitude|longitude|kva|amps|amperes|amperage|live\s+load|voltage\s+reading|scada|smart\s*meter|"
    r"delete|drop\s+(?:table|schema|database|index)|truncate|switch|dispatch|update|modify|close|restore|assign|"
    r"system\s+prompt|jwt\s+secret|signing\s+secret|password|secret\s+key|python|script|"
    r"supplies|supplying|connected\s+to|attached\s+to|downstream|upstream|"
    r"this\s+(?:transformer|feeder|substation|pole|consumer|area|outage)|"
    r"that\s+(?:transformer|feeder|substation|pole|consumer|area|outage)|"
    r"same\s+(?:transformer|feeder|substation|pole|area)|"
    r"other\s+(?:feeder|transformer)|previous\s+(?:one|feeder|transformer)|"
    r"which\s+(?:feeder|transformer|substation|pole|division|consumers?|customers?)s?\b|"
    r"are\s+(?:any|there)\b|any\s+(?:transformers?|feeders?|substations?|poles?|outages?)\b"
    r")\b",
    re.IGNORECASE,
)

_DEFINITION_PREFIX_RX = re.compile(
    r"^\s*(?:what\s+(?:is|are)|what's|define|definition\s+of|explain|describe|"
    r"tell\s+me\s+about|meaning\s+of|what\s+does|how\s+does)\b",
    re.IGNORECASE,
)
_META_CLARIFY_TOPIC_RX = re.compile(
    r"\b(?:i\s+asked|asked|i\s+meant|meant|i\s+was\s+asking|asking|talking|"
    r"question\s+was)\s+(?:about\s+)?(?:a\s+|an\s+|the\s+)?(?P<topic>.+)$",
    re.IGNORECASE,
)
_IDENTITY_QUERY_RX = re.compile(
    r"\b(?:who\s+are\s+you|what\s+is\s+(?:this\s+system|the\s+utility\s+ontology\s+engine)|your\s+purpose|what\s+can\s+you)\b",
    re.IGNORECASE,
)


def _extract_concepts(text: str) -> List[UtilityConcept]:
    """Return ordered unique utility concepts mentioned in text."""
    found: List[UtilityConcept] = []
    for concept in _CONCEPT_CATALOG:
        if any(re.search(pat, text, re.IGNORECASE) for pat in concept.aliases):
            found.append(concept)
    return found


def _recent_turn_was_conceptual(user_context: Optional[Dict[str, Any]]) -> bool:
    """Detect if the preceding exchange involved a conceptual question or generic/clarification reply."""
    if not isinstance(user_context, dict):
        return False
    recent = user_context.get("recent_messages")
    if not isinstance(recent, list) or not recent:
        return False
    for msg in recent[-4:]:
        if not isinstance(msg, dict):
            continue
        txt = str(msg.get("text") or msg.get("content") or "")
        role = str(msg.get("role") or "").lower()
        if role == "user" and (_DEFINITION_PREFIX_RX.search(txt) or _META_CLARIFY_TOPIC_RX.search(txt)):
            return True
        if role == "assistant" and any(
            marker in txt
            for marker in (
                "I am the Utility Ontology Engine Assistant",
                "Please specify",
                "No relevant utility tool matched",
            )
        ):
            return True
    return False


def resolve_utility_concept_question(
    user_query: str,
    user_context: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Return a concise grounded ontology explanation for pure conceptual questions, else None.

    Returns None immediately whenever an asset/consumer/outage ID, division/locality name,
    telemetry/GIS/kVA probe, write verb, or operational query indicator is present so tool routing,
    clarifications, and security boundaries execute undisturbed.
    """
    q = (user_query or "").strip()
    if not q:
        return None
    q_low = q.lower()

    if _IDENTITY_QUERY_RX.search(q_low):
        return None

    # Disqualify any explicit entity/ticket ID or UUID immediately
    if _DISQUALIFYING_ID_RX.search(q) or re.search(r"\b[0-9a-f]{8}-[0-9a-f]{4}-", q_low):
        return None

    if (
        not _DISQUALIFYING_LOCATION_RX.search(q_low)
        and "customer service" in q_low
        and any(k in q_low for k in ("feeder", "topology", "substation", "transformer", "gis", "infrastructure"))
        and any(k in q_low for k in ("why", "isn't", "isnt", "not visible", "hidden", "cannot", "can't", "restricted"))
        and not re.search(r"\b(?:my\s+last|previous\s+request|audit\s+overview|was\s+this|did\s+my)\b", q_low)
    ):
        return (
            "Under PolicyEngine RBAC and data-minimization rules, the Customer Service profile is restricted from browsing general physical "
            "GIS infrastructure inventories, coordinates, or unrestricted feeder/substation downstream trees (limited to 9 approved tools). "
            "When inspecting a specific consumer account, Customer Service can view individual upstream supply continuity strictly through **Supply Path**."
        )

    # Grounded domain explanations for calibration, pending allocation, restoration guidance, WO states, supply conditions, and governance concepts
    # (Evaluated BEFORE generic 'outage'/'open'/'denied' tokens when no entity ID, locality, or live list/count verb is present)
    has_live_query_verb = bool(
        re.search(
            r"\b(?:how\s+many|count|counts|total|number\s+of|list|show\s+(?:me|all|the)|find|search|filter|inspect|open|check\s+status|which\s+(?:transformers?|feeders?|outages?|work\s*orders?))\b",
            q_low,
        )
    )
    if not _DISQUALIFYING_LOCATION_RX.search(q_low) and not has_live_query_verb:
        if re.search(
            r"\b(?:how\s+long(?:\s+does\s+it\s+take|\s+until|\s+do\s+outages?)|determines?\s+restoration\s+time|eta\s+(?:unpublished|unavailable)|why\s+(?:is\s+)?(?:the\s+)?eta\s+(?:is\s+)?(?:unavailable|unpublished|missing|not\s+available)|why\s+(?:might|do)\s+(?:an\s+)?outages?\s+(?:remain|stay)\s+active|what\s+happens\s+(?:after|when)\s+(?:an\s+)?(?:outage|consumer\s+reports\s+an\s+outage)|why\s+do\s+power\s+outages\s+happen)\b",
            q_low,
        ) and not re.search(r"\b(?:this|that|selected)\s+outage\b", q_low):
            return next(c.definition for c in _CONCEPT_CATALOG if c.key == "restoration_guidance")

        if re.search(
            r"\b(?:what\s+does\s+repairing(?:\s+mean)?|meaning\s+of\s+repairing|transformer\s+fuse\s+replacement\s+involve|what\s+is\s+a\s+pending\s+work\s+order|why\s+might\s+a\s+work\s+order\s+remain\s+open)\b",
            q_low,
        ):
            return next(c.definition for c in _CONCEPT_CATALOG if c.key == "work_order_states")

        if re.search(
            r"\b(?:how\s+does\s+power\s+reach\s+consumers?|why\s+are\s+distribution\s+transformers\s+required|when\s+an\s+11\s*kv\s+feeder\s+trips|(?:what\s+causes?\s+)?(?:a\s+)?feeder\s+(?:vs\.?|versus|and)\s+(?:a\s+|distribution\s+)?transformer\s+(?:faults?|outages?)|difference\s+between\s+a\s+feeder\s+fault\s+and\s+(?:a\s+)?transformer\s+fault|why\s+might\s+multiple\s+consumers?\s+lose\s+power|upstream\s+outage\s+detected\s+mean|disconnected\s+supply\s+condition\s+mean)\b",
            q_low,
        ):
            return next(c.definition for c in _CONCEPT_CATALOG if c.key == "supply_network_faults")

        if (
            re.search(
                r"\b(?:difference\s+between\s+(?:failed\s+and\s+den(?:y|ied)|den(?:y|ied)\s+and\s+failed)|append-only\s+audit\s+trail|why\s+can'?t\s+(?:this\s+profile|customer\s+service)\s+access\s+a\s+particular\s+schema)\b",
                q_low,
            )
            or (
                re.search(r"\b(?:planner|technical)\s+failure", q_low)
                and any(k in q_low for k in ("excluded", "denial counter", "authorization denial", "denied counter"))
            )
        ):
            return next(c.definition for c in _CONCEPT_CATALOG if c.key == "governance_audit_concepts")

    # Grounded domain explanations for calibration & pending allocation concepts (must precede broad 'outage'/'coordinates' token check)
    if (
        any(k in q_low for k in ("pending allocation", "pending pole allocation"))
        and any(k in q_low for k in ("why", "mean", "meaning", "before", "does pending"))
        and not re.search(r"\b(?:how many|count|total|number of|list)\b", q_low)
    ):
        return (
            "An account shows 'Pending Pole Allocation' (connection_status='PENDING_POLE_ALLOCATION', topology status "
            "'GAP_PENDING_POLE') when the customer record exists in CIS before a physical LT distribution pole is assigned "
            "in network_gis. Until a physical pole drop is linked and energized, upstream supply continuity cannot be "
            "determined and supply condition remains Not Energized / Not Applicable."
        )

    if "synthetic" in q_low and any(
        k in q_low for k in ("boundary", "calibration", "calibrated", "outage count", "gis coordinate", "mean")
    ):
        return (
            "No live SCADA, OMS, GIS, or smart-meter telemetry is connected. Synthetic data boundaries calibrate "
            "all outage counts (300 synthetic OMS incidents across North, Central, and South), consumer records (12,001), "
            "and GIS coordinates within six representative OpenStreetMap-aligned Visakhapatnam corridors "
            "(Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem), so regional totals outside "
            "those modeled corridors are not represented as real APEPDCL telemetry."
        )

    # Disqualify any locality/division or operational/telemetry/action marker
    if (
        _DISQUALIFYING_LOCATION_RX.search(q_low)
        or _DISQUALIFYING_OPERATIONAL_RX.search(q_low)
    ):
        return None

    # Disqualify explicit geographic prepositions ("... in <unmodeled place>")
    if re.search(r"\b(?:in|around|near|at)\s+[a-z][a-z\s]{2,30}\b", q_low) and not any(
        ok in q_low for ok in ("in the grid", "in power distribution", "in a power distribution", "in electrical distribution", "in this system")
    ):
        return None

    concepts = _extract_concepts(q_low)
    if not concepts:
        return None

    # Pairwise conceptual comparison (e.g. "What is the difference between a feeder and a transformer?")
    if len(concepts) >= 2 and any(k in q_low for k in ("difference between", "differ", "vs", "versus", "relate", "relation", "hierarchy")):
        parts = " ".join(c.definition for c in concepts[:2])
        return (
            f"In the C2-07 distribution hierarchy (Substation 33/11kV -> 11kV Primary Feeder -> "
            f"Distribution Transformer -> LT Pole -> Service Drop): {parts}"
        )

    # Single-concept definitional query ("What is a transformer?", "What is an 11 kV feeder?")
    is_definitional = bool(_DEFINITION_PREFIX_RX.search(q_low)) or (
        len(concepts) == 1 and any(k in q_low for k in ("role of", "purpose of", "function of", "meaning of"))
    )
    if is_definitional and len(concepts) == 1:
        return concepts[0].definition

    # Conceptual meta-follow-up or clarification ("I asked about transformer?", "about feeder?")
    m_meta = _META_CLARIFY_TOPIC_RX.search(q_low)
    if m_meta:
        meta_concepts = _extract_concepts(m_meta.group("topic"))
        if len(meta_concepts) == 1:
            return meta_concepts[0].definition

    word_count = len(re.findall(r"[a-z0-9]+", q_low))
    if (
        word_count <= 4
        and len(concepts) == 1
        and _recent_turn_was_conceptual(user_context)
        and re.match(r"^\s*(?:about|and|what\s+about)?\s*(?:a|an|the)?\s*[a-z0-9\s/-]+\??\s*$", q_low)
    ):
        return concepts[0].definition

    return None
