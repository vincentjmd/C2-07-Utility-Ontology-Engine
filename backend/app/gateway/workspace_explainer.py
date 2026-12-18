"""Role-safe WorkspaceSnapshot sanitization and page-aware conversational explanations.

Supports all 19 workspace features across the five personas while enforcing:
- Role and division-scope boundaries (no PII or restricted GIS leakage)
- Honest reporting when data is loading, unavailable, errored, or empty
- Strict separation between page explanations (`NOT_REQUIRED`) and operational/conceptual queries
"""

import re
from typing import Any, Dict, List, Optional


FEATURE_DESCRIPTIONS: Dict[tuple[str, str], Dict[str, str]] = {
    ("control_room", "console"): {
        "name": "Operational Console",
        "purpose": "Interactive Visakhapatnam GIS distribution map paired with the AI operations console and real-time disturbance glance bar.",
    },
    ("control_room", "dashboard"): {
        "name": "Grid Dashboard",
        "purpose": "Division-filterable grid asset inventory, active outages, WFM work orders, CIS complaints, IEEE 1366 reliability indices (SAIFI/SAIDI/CAIDI), and PostgreSQL schema health.",
    },
    ("control_room", "topology"): {
        "name": "Topology Explorer",
        "purpose": "Read-only electrical hierarchy tracing upstream consumer supply paths and downstream substation, feeder, and transformer trees.",
    },
    ("control_room", "audit"): {
        "name": "Governance & Audit Trace",
        "purpose": "Immutable gateway audit log monitoring query execution outcomes (SUCCESS vs DENIED vs FAILED), policy decisions, and child tool traces.",
    },
    ("field_engineer", "overview"): {
        "name": "Field Overview",
        "purpose": "Division-scoped engineering summary combining local grid metrics, an inline GIS preview, active work order alerts, and quick inspections.",
    },
    ("field_engineer", "gis"): {
        "name": "Local GIS",
        "purpose": "Division-restricted geographic asset map displaying authorized substations, transformers, feeders, and pole-level drilldowns.",
    },
    ("field_engineer", "topology"): {
        "name": "Asset Topology",
        "purpose": "Division-scoped upstream consumer supply paths and downstream substation, feeder, and transformer connectivity views.",
    },
    ("field_engineer", "workorders"): {
        "name": "Work Orders",
        "purpose": "Read-only WFM field work order queue filtered by status, priority, and division locality, including OMS conflict flags.",
    },
    ("customer_service", "lookup"): {
        "name": "Customer Lookup",
        "purpose": "PII-minimized consumer supply-status and active outage check without exposing restricted GIS infrastructure coordinates.",
    },
    ("customer_service", "complaints"): {
        "name": "Complaint History",
        "purpose": "CIS consumer complaint docket viewer with filters by status, locality, category, and docket or consumer ID.",
    },
    ("customer_service", "connections"): {
        "name": "Consumer Directory",
        "purpose": "Paginated consumer account directory filtered by locality, connection state (CONNECTED vs PENDING_POLE_ALLOCATION), and supply condition.",
    },
    ("customer_service", "supplypath"): {
        "name": "Supply Path",
        "purpose": "Consumer upstream supply continuity view tracing from meter and pole to transformer, feeder, and substation while keeping infrastructure exploration restricted.",
    },
    ("auditor", "audit_log"): {
        "name": "Audit Overview",
        "purpose": "Circle-wide read-only audit ledger tracking request outcomes (SUCCESS, DENIED policy blocks, and FAILED technical/planner errors) with detailed trace inspection.",
    },
    ("auditor", "governance"): {
        "name": "Access Governance",
        "purpose": "RBAC policy verification panel summarizing role permissions, fail-closed division isolation, write refusals, and audit log immutability.",
    },
    ("auditor", "provenance"): {
        "name": "Data Provenance",
        "purpose": "PostgreSQL logical schema lineage (network_gis, cis, oms, wfm, audit), table/row inventories, and synthetic demonstration data disclosures.",
    },
}

_FORBIDDEN_SNAPSHOT_KEYS = {
    "phone",
    "mobile",
    "contact_phone",
    "contact_phone_mask",
    "email",
    "billing_address",
    "street_address",
    "home_address",
    "customer_name",
    "password",
    "secret",
    "jwt",
    "token",
    "sql",
    "stack_trace",
    "traceback",
    "coordinates",
    "latitude",
    "longitude",
}

_GIS_INFRA_KEYS = {
    "selected_asset_id",
    "selected_asset_type",
    "map_area",
    "map_assets_count",
    "map_boundaries_count",
    "map_transformers_count",
    "map_feeders_count",
    "map_poles_count",
    "highlighted_count",
    "pole_drilldown_id",
    "pole_drilldown_count",
    "capacity_kva",
    "voltage_kv",
    "active_legend",
}

_SENSITIVE_TEXT_RX = re.compile(
    r"(?:\[SQL:|SELECT\s+|INSERT\s+INTO|Traceback|postgresql://|psycopg|asyncpg|secret|password)",
    re.IGNORECASE,
)

# Operational / lookup / mutation indicators that must NEVER be hijacked as passive page explanations
_OPERATIONAL_DISQUALIFIERS_RX = re.compile(
    r"\b(?:"
    r"filter|search\s+for|find\s+(?:all|me|consumer|outage|work|complaint|transformer|pole)|"
    r"list\s+(?:all|active|open|failed|denied)|"
    r"show\s+(?:me\s+)?(?:failed|denied|active|open|all|consumers?|outages?|work\s*orders?|complaints?|transformers?|feeders?|substations?|poles?|hierarchy|audit)|"
    r"how\s+many|count\s+|compare\s+|versus|"
    r"clear\s+(?:all\s+|the\s+)?filters?|reset\s+(?:all\s+|the\s+)?filters?|"
    r"take\s+me\s+(?:back\s+)?to|switch\s+to|go\s+to|navigate\s+to|return\s+to|bring\s+up|"
    r"why\s+(?:did|was)\s+(?:this|that|it|the\s+(?:request|query|audit))|"
    r"what\s+(?:went\s+wrong|caused|happened|tool\s+caused)|(?:entire|complete)\s+execution|"
    r"delete|update|modify|change|set\s+|close\s+|open\s+(?:breaker|the\s+(?:grid\s+dashboard|operational\s+console|topology|work\s+orders?|consumer\s+directory|complaint\s+history|customer\s+lookup|supply\s+path|local\s+gis|field\s+overview|audit|access\s+governance|data\s+provenance))|"
    r"switch|dispatch|schedule|restore|assign|override|"
    r"system\s+prompt|jwt\s+secret|signing\s+secret|password|amperage|amps|live\s+load|scada|gps|coordinates?|latitude|longitude|phone|mobile|street\s+address|home\s+address|"
    r"what\s+is\s+(?:a|an)\s+(?:transformer|feeder|substation|pole|service\s+(?:drop|connection))"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_ENTITY_ID_RX = re.compile(
    r"\b(?:dts|tr|fdr|sub|pol|p|cons|wo|cmp|out)-[a-z0-9-]+\b|(?<![a-z0-9-])\d{3,8}(?![a-z0-9-])",
    re.IGNORECASE,
)

_PAGE_EXPLANATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bwhat\s+am\s+i\s+looking\s+at\b", re.IGNORECASE),
    re.compile(r"\bwhat(?:'s|\s+is)\s+(?:shown|displayed|visible|on)\s+(?:here|this\s+(?:page|screen|tab|view|dashboard|workspace|table|chart|map|panel))\b", re.IGNORECASE),
    re.compile(r"\b(?:explain|summarize|describe|overview|walk\s+me\s+through)\s+(?:this|the\s+current|current|my)?\s*(?:page|screen|view|tab|dashboard|workspace|console|explorer|directory|panel|overview|map|section)\b", re.IGNORECASE),
    re.compile(r"\bgive\s+(?:me\s+)?(?:a\s+|an\s+)?(?:quick\s+)?(?:overview|summary)\s+of\s+(?:this|the|my)?\s*(?:workspace|page|view|tab|dashboard|screen|table|data)\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+(?:do|does)\s+(?:these|this|those|the)\s+(?:numbers?|metrics?|kpis?|indices|counts?|stats?|figures?|values?|cards?)\s+(?:mean|represent|show|indicate)\b", re.IGNORECASE),
    re.compile(r"\b(?:explain|summarize|describe|tell\s+me\s+about|what\s+(?:is|are|do|does))\s+(?:these|this|those|the)\s+(?:charts?|graphs?|bars?|tables?|rows?|warnings?|alerts?|banners?|discrepanc(?:y|ies)|conflicts?|metrics?|numbers?|indices|figures?)\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+(?:does|do)\s+(?:this|that|the)\s+(?:warning|alert|banner|discrepancy|conflict|notice|badge|status)\s+mean\b", re.IGNORECASE),
    re.compile(r"\b(?:why\s+is\s+(?:that|this|the)|what\s+about\s+the)\s+(?:warning|alert|banner|discrepancy|conflict|notice)\b", re.IGNORECASE),
    re.compile(r"\b(?:explain|describe|tell\s+me\s+about)\s+(?:the\s+)?selected\s+(?:asset|transformer|feeder|substation|pole|consumer|customer|work\s*order|complaint|audit|record|schema|division)\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+is\s+(?:this|the)\s+(?:table|chart|graph|map|list|panel|section|view)\s+showing\b", re.IGNORECASE),
    re.compile(r"\bdifference\s+between\s+(?:failed\s+and\s+den(?:y|ied)|den(?:y|ied)\s+and\s+failed|displayed\s+and\s+total)\b", re.IGNORECASE),
    re.compile(r"\b(?:what\s+(?:does|do)|explain)\s+(?:saifi|saidi|caidi)\b", re.IGNORECASE),
    re.compile(r"\b(?:what\s+(?:are|do)\s+(?:the\s+)?(?:blue|red|amber|green|purple)\s+(?:marks?|dots?|pins?|stars?|lines?|icons?|symbols?|colors?)|explain\s+(?:the\s+)?(?:map\s+)?legend|grid\s+symbology)\b", re.IGNORECASE),
)


def _clean_scalar(val: Any, max_len: int = 160) -> Any:
    if val is None or isinstance(val, (bool, int, float)):
        return val
    s = str(val).strip()
    if not s or _SENSITIVE_TEXT_RX.search(s):
        return None
    return s[:max_len]


def sanitize_workspace_snapshot(
    raw_snapshot: Any,
    user_role: str,
    division_scope: str,
    active_tab: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Produce a bounded, role-safe, division-validated workspace snapshot."""
    if not isinstance(raw_snapshot, dict):
        return None

    role = (user_role or "").lower()
    scope = (division_scope or "ALL").upper()
    snap_tab = str(raw_snapshot.get("active_tab") or "").lower().strip()
    expected_tab = (active_tab or "").lower().strip()

    def _sanitize_value(k: str, v: Any, depth: int = 0) -> Any:
        kl = k.lower()
        if kl in _FORBIDDEN_SNAPSHOT_KEYS:
            return None
        if role == "customer_service" and kl in _GIS_INFRA_KEYS and expected_tab != "supplypath":
            return None
        if depth > 3:
            return None
        if isinstance(v, dict):
            out_d: Dict[str, Any] = {}
            for dk, dv in list(v.items())[:24]:
                sv = _sanitize_value(str(dk), dv, depth + 1)
                if sv is not None:
                    out_d[str(dk)] = sv
            return out_d
        if isinstance(v, list):
            out_l: List[Any] = []
            for item in v[:12]:
                if isinstance(item, dict):
                    cleaned_item = _sanitize_value(k, item, depth + 1)
                    if cleaned_item:
                        out_l.append(cleaned_item)
                else:
                    sc = _clean_scalar(item, 80)
                    if sc is not None:
                        out_l.append(sc)
            return out_l
        return _clean_scalar(v)

    sanitized: Dict[str, Any] = {}
    for k, v in list(raw_snapshot.items())[:24]:
        sv = _sanitize_value(str(k), v, 0)
        if sv is not None:
            sanitized[str(k)] = sv

    # Enforce division isolation on division-scoped users so stale cross-division UI state cannot leak
    snap_div = str(sanitized.get("selected_division") or sanitized.get("division_scope") or "").upper()
    if scope != "ALL" and snap_div and snap_div != "ALL" and snap_div != scope:
        sanitized["stale"] = True
        sanitized["stale_reason"] = f"Snapshot division '{snap_div}' does not match authorized scope '{scope}'."
        sanitized.pop("metrics", None)
        sanitized.pop("selected_entity", None)
        sanitized.pop("records", None)

    if snap_tab and expected_tab and snap_tab != expected_tab:
        sanitized["stale"] = True
        sanitized["stale_reason"] = f"Snapshot tab '{snap_tab}' differs from active tab '{expected_tab}'."

    return sanitized


def is_page_explanation_query(
    user_query: str,
    user_context: Optional[Dict[str, Any]] = None,
) -> bool:
    """Return True when the query asks to explain/summarize the active visible workspace."""
    q = (user_query or "").strip()
    if not q:
        return False
    q_low = q.lower()

    if _OPERATIONAL_DISQUALIFIERS_RX.search(q_low):
        return False
    if _EXPLICIT_ENTITY_ID_RX.search(q):
        return False
    # Locality filtering queries ("Madhurawada outages", "Siripuram consumers") belong to operational tools
    if re.search(
        r"\b(?:siripuram|waltair|madhurawada|mvp\s+colony|gajuwaka|kurmannapalem|bhimili|yendada|rushikonda)\b",
        q_low,
    ) and not re.search(r"\b(?:what\s+am\s+i\s+looking\s+at|explain\s+this|summarize\s+this|selected)\b", q_low):
        return False

    return any(pat.search(q) for pat in _PAGE_EXPLANATION_PATTERNS)


def _fmt_num(val: Any) -> str:
    if val is None or val == "":
        return "unavailable"
    if isinstance(val, float):
        return f"{val:,.2f}"
    if isinstance(val, int):
        return f"{val:,}"
    return str(val)


def _explain_dashboard(snap: Dict[str, Any], scope: str, role: str) -> str:
    selected_div = str(snap.get("selected_division") or scope or "ALL")
    metrics = snap.get("metrics") if isinstance(snap.get("metrics"), dict) else {}
    inv = metrics.get("grid_inventory") if isinstance(metrics.get("grid_inventory"), dict) else {}
    op = metrics.get("operational_status") if isinstance(metrics.get("operational_status"), dict) else {}
    rel = metrics.get("reliability_indices") if isinstance(metrics.get("reliability_indices"), dict) else {}
    cats = metrics.get("consumer_categories") if isinstance(metrics.get("consumer_categories"), dict) else {}
    if not inv:
        flat_inv = {
            k: snap.get(k)
            for k in ("substations_count", "feeders_count", "transformers_count", "poles_count", "consumers_count", "connections_count")
            if snap.get(k) is not None
        }
        if flat_inv:
            inv = flat_inv
    if not op:
        flat_op = {
            k: snap.get(k)
            for k in ("active_outages", "restored_outages", "total_work_orders", "open_work_orders", "total_complaints", "active_complaints", "conflicts_detected")
            if snap.get(k) is not None
        }
        if flat_op:
            op = flat_op
    chart = snap.get("synced_chart") if isinstance(snap.get("synced_chart"), dict) else None
    selected_schema = snap.get("selected_schema")

    parts = [
        f"You are viewing the **Grid Dashboard** as `{role}` filtered to **{selected_div}**."
    ]
    if inv:
        inv_segs = []
        if inv.get("substations_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('substations_count'))} primary substation(s)")
        if inv.get("feeders_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('feeders_count'))} 11 kV feeder(s)")
        if inv.get("transformers_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('transformers_count'))} distribution transformer(s)")
        if inv.get("poles_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('poles_count'))} LT pole(s)")
        if inv.get("consumers_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('consumers_count'))} consumer account(s)")
        if inv.get("connections_count") is not None:
            inv_segs.append(f"{_fmt_num(inv.get('connections_count'))} metered service connection(s)")
        if inv_segs:
            parts.append("Visible Grid Inventory shows " + ", ".join(inv_segs) + ".")
    else:
        parts.append("Grid Inventory cards are not loaded yet in the current view snapshot.")

    if op:
        op_segs = []
        if op.get("active_outages") is not None:
            op_segs.append(f"{_fmt_num(op.get('active_outages'))} active outage(s)")
        if op.get("restored_outages") is not None:
            op_segs.append(f"{_fmt_num(op.get('restored_outages'))} restored outage(s)")
        if op.get("total_work_orders") is not None or op.get("open_work_orders") is not None:
            op_segs.append(
                f"{_fmt_num(op.get('total_work_orders'))} field work order(s) ({_fmt_num(op.get('open_work_orders'))} open/on-site)"
            )
        if op.get("total_complaints") is not None or op.get("active_complaints") is not None:
            op_segs.append(
                f"{_fmt_num(op.get('total_complaints'))} consumer complaint(s) ({_fmt_num(op.get('active_complaints'))} active)"
            )
        if op_segs:
            parts.append("Operational Disturbances currently show " + ", ".join(op_segs) + ".")
        conflicts = int(op.get("conflicts_detected") or 0)
        if conflicts > 0:
            parts.append(
                f"Warning Banner: **{conflicts} cross-system OMS/WFM discrepancy ticket(s)** are flagged where OMS marks an incident RESTORED while WFM crew work orders remain active/ON_SITE."
            )

    if rel:
        parts.append(
            "Synthetic IEEE 1366 Reliability Indices shown: "
            f"SAIFI={rel.get('saifi')}, SAIDI={rel.get('saidi')} min/cust, CAIDI={rel.get('caidi')} min/int "
            "(strictly illustrative synthetic metrics from simulated timestamps, not live SCADA telemetry)."
        )

    if cats:
        parts.append(
            "APERC Tariff Categories: "
            f"Domestic={_fmt_num(cats.get('domestic'))}, Commercial={_fmt_num(cats.get('commercial'))}, "
            f"Industrial={_fmt_num(cats.get('industrial'))}, Agricultural/General={_fmt_num(cats.get('agricultural'))}."
        )

    if chart and chart.get("labels") and chart.get("series"):
        pairs = ", ".join(f"{l}={v}" for l, v in zip(chart["labels"], chart["series"]))
        parts.append(f"Highlighted Chart (**{chart.get('title', 'Workspace Chart')}**): {pairs}.")

    if selected_schema:
        parts.append(f"PostgreSQL Source Health panel is focused on schema `{selected_schema}`.")
    return " ".join(parts)


def _explain_console_or_gis(snap: Dict[str, Any], tab: str, role: str, scope: str) -> str:
    label = "Operational Console" if tab == "console" else ("Field Overview" if tab == "overview" else "Local GIS")
    area = snap.get("selected_area") or snap.get("locality") or "unspecified area"
    total_assets = snap.get("map_assets_count")
    bnd_cnt = snap.get("map_boundaries_count")
    tx_cnt = snap.get("map_transformers_count")
    fdr_cnt = snap.get("map_feeders_count")
    sub_cnt = snap.get("map_substations_count")
    poles_cnt = snap.get("map_poles_count")
    selected_tx = snap.get("selected_asset_id")
    highlighted = snap.get("highlighted_count")
    op = snap.get("operational_summary") if isinstance(snap.get("operational_summary"), dict) else {}

    parts = [
        f"You are viewing **{label}** as `{role}` (authorized division scope: `{scope}`), focused on GIS extent **{area}**."
    ]
    if total_assets is not None:
        detail_parts = []
        if bnd_cnt is not None:
            detail_parts.append(f"{_fmt_num(bnd_cnt)} area boundary")
        if sub_cnt is not None:
            detail_parts.append(f"{_fmt_num(sub_cnt)} substations")
        if fdr_cnt is not None:
            detail_parts.append(f"{_fmt_num(fdr_cnt)} feeders")
        if tx_cnt is not None:
            detail_parts.append(f"{_fmt_num(tx_cnt)} transformers")
        parts.append(
            f"Currently loaded on the map: {_fmt_num(total_assets)} GeoJSON feature(s)"
            + (f" ({', '.join(detail_parts)})" if detail_parts else "")
            + (f", with {_fmt_num(poles_cnt)} drilldown pole(s) rendered." if poles_cnt else ".")
        )
    else:
        parts.append("Map feature geometry counts are not currently populated in the snapshot.")

    if selected_tx:
        parts.append(f"Selected transformer drilldown active: `{selected_tx}`.")
    if highlighted:
        parts.append(f"AI map highlight overlay is active on **{highlighted} asset(s)**.")

    if op:
        parts.append(
            "Glance bar metrics: "
            f"Active Outages={_fmt_num(op.get('active_outages'))}, Restored={_fmt_num(op.get('restored_outages'))}, "
            f"OMS/WFM Conflicts Detected={_fmt_num(op.get('conflicts_detected'))}."
        )
    if tab == "overview" and isinstance(snap.get("overview_metrics"), dict):
        om = snap["overview_metrics"]
        parts.append(
            f"Division overview KPIs: Substations={_fmt_num(om.get('substations'))}, Feeders={_fmt_num(om.get('feeders'))}, "
            f"Transformers={_fmt_num(om.get('transformers'))}, Poles={_fmt_num(om.get('poles'))}, "
            f"Active Outages={_fmt_num(om.get('active_outages'))}, Open Work Orders={_fmt_num(om.get('open_work_orders'))}."
        )
    return " ".join(parts)


def _explain_topology(snap: Dict[str, Any], tab: str, role: str, scope: str) -> str:
    label = (
        "Supply Path"
        if tab == "supplypath"
        else ("Asset Topology" if role == "field_engineer" else "Topology Explorer")
    )
    mode = snap.get("topology_mode") or "consumer"
    search_id = snap.get("search_id")
    loaded_id = snap.get("loaded_entity_id")
    loaded_type = snap.get("loaded_entity_type") or mode
    topo_status = snap.get("topology_status")
    counts = snap.get("topology_counts") if isinstance(snap.get("topology_counts"), dict) else {}
    view_mode = snap.get("view_mode") or "simple"

    parts = [
        f"You are viewing **{label}** as `{role}` (scope: `{scope}`) in **{mode}** mode ({view_mode} view)."
    ]
    if role == "customer_service":
        parts.append(
            "Note: Infrastructure downstream exploration (substation/feeder/transformer trees) is restricted for Customer Service; only consumer-level upstream Supply Path Continuity is permitted."
        )
    if loaded_id:
        parts.append(
            f"Currently loaded `{loaded_type}` hierarchy: **`{loaded_id}`**"
            + (f" (topology status: `{topo_status}`)." if topo_status else ".")
        )
        if counts:
            cnt_bits = ", ".join(f"{k}={_fmt_num(v)}" for k, v in counts.items() if v is not None)
            if cnt_bits:
                parts.append(f"Visible tree counts: {cnt_bits}.")
    elif search_id:
        parts.append(f"Search box currently holds `{search_id}`, with no loaded hierarchy card displayed yet.")
    else:
        parts.append("No entity hierarchy is currently loaded.")
    return " ".join(parts)


def _explain_audit(snap: Dict[str, Any], tab: str, role: str, scope: str) -> str:
    label = "Audit Overview" if tab == "audit_log" else "Governance & Audit Trace"
    displayed = snap.get("displayed_count")
    total = snap.get("total_count")
    filters = snap.get("filters") if isinstance(snap.get("filters"), dict) else {}
    status_counts = snap.get("status_counts") if isinstance(snap.get("status_counts"), dict) else {}
    selected_req = snap.get("selected_request_id")
    selected_summary = snap.get("selected_audit_summary") if isinstance(snap.get("selected_audit_summary"), dict) else {}

    parts = [f"You are viewing **{label}** as `{role}` (scope: `{scope}`)."]
    if displayed is not None or total is not None:
        parts.append(
            f"Displaying **{_fmt_num(displayed)} audit log row(s)** on the current view out of **{_fmt_num(total)} matching database record(s)**."
        )
    if status_counts:
        parts.append(
            "Displayed breakdown: "
            f"SUCCESS={_fmt_num(status_counts.get('SUCCESS'))}, "
            f"DENIED={_fmt_num(status_counts.get('DENIED'))}, "
            f"FAILED={_fmt_num(status_counts.get('FAILED'))}."
        )
    if filters:
        f_txt = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, "", "ALL"))
        if f_txt:
            parts.append(f"Active filters: {f_txt}.")
    if selected_req:
        case_detail = ""
        if selected_summary:
            case_detail = (
                f" (policy={selected_summary.get('policy_decision', 'unknown')}, "
                f"status={selected_summary.get('overall_status', 'unknown')}"
                + (f", intent={selected_summary['resolved_intent']}" if selected_summary.get("resolved_intent") else "")
                + ")"
            )
        parts.append(f"Detailed trace inspector is open for request `{selected_req}`{case_detail}.")
    parts.append(
        "Status distinction: **DENIED / DENY** means gateway RBAC or division-scope policy intentionally blocked an unauthorized action, whereas **FAILED** indicates a technical/execution or planner error."
    )
    return " ".join(parts)


def _explain_workorders(snap: Dict[str, Any], role: str, scope: str) -> str:
    displayed = snap.get("displayed_count")
    total = snap.get("total_count")
    counts = snap.get("summary_counts") if isinstance(snap.get("summary_counts"), dict) else {}
    filters = snap.get("filters") if isinstance(snap.get("filters"), dict) else {}
    selected_wo = snap.get("selected_work_order_id")

    parts = [f"You are viewing **Work Orders** (Read-Only WFM queue) as `{role}` for `{scope}`."]
    if displayed is not None or total is not None:
        parts.append(
            f"Showing **{_fmt_num(displayed)} work order row(s)** on screen out of **{_fmt_num(total)} total matching work order(s)**."
        )
    if counts:
        parts.append(
            f"Queue counts: open/active={_fmt_num(counts.get('open'))}, completed={_fmt_num(counts.get('completed'))}, OMS/WFM conflicts={_fmt_num(counts.get('conflict'))}."
        )
    if filters:
        f_txt = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, "", "ALL"))
        if f_txt:
            parts.append(f"Active filters: {f_txt}.")
    if selected_wo:
        parts.append(f"Selected work order highlighted: `{selected_wo}`.")
    return " ".join(parts)


def _explain_customer_service(snap: Dict[str, Any], tab: str, role: str, scope: str) -> str:
    if tab == "lookup":
        cons = snap.get("selected_consumer") if isinstance(snap.get("selected_consumer"), dict) else {}
        search_val = snap.get("search_query")
        parts = [f"You are viewing **Customer Lookup** (PII-minimized) as `{role}` (scope: `{scope}`)."]
        if cons and cons.get("customer_id"):
            parts.append(
                f"Currently displayed account `{cons.get('customer_id')}` "
                f"(division `{cons.get('division_id', 'unknown')}`"
                + (f", locality {cons['locality']}" if cons.get("locality") else "")
                + f"): account_status={cons.get('account_status', 'unknown')}, "
                f"connection_status={cons.get('connection_status', 'unknown')}, "
                f"supply_status={cons.get('supply_status', 'unknown')}."
            )
            if cons.get("active_outage_id"):
                parts.append(f"Linked active outage: `{cons['active_outage_id']}`.")
        elif search_val:
            parts.append(f"Search input holds `{search_val}` with no consumer lookup result card loaded.")
        else:
            parts.append("No consumer account is currently loaded in the lookup card.")
        parts.append("Restricted GIS coordinates and transformer/substation infrastructure layers are excluded from Customer Lookup.")
        return " ".join(parts)

    if tab == "complaints":
        displayed = snap.get("displayed_count")
        total = snap.get("total_count")
        filters = snap.get("filters") if isinstance(snap.get("filters"), dict) else {}
        sel_cmp = snap.get("selected_complaint_id")
        parts = [f"You are viewing **Complaint History** as `{role}` (CIS docket table)."]
        if displayed is not None or total is not None:
            parts.append(f"Showing **{_fmt_num(displayed)} complaint row(s)** on page out of **{_fmt_num(total)} matching docket(s)**.")
        if filters:
            f_txt = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, "", "ALL"))
            if f_txt:
                parts.append(f"Active filters: {f_txt}.")
        if sel_cmp:
            parts.append(f"Selected complaint docket: `{sel_cmp}`.")
        return " ".join(parts)

    # connections -> Consumer Directory
    displayed = snap.get("displayed_count")
    matching = snap.get("total_count")
    baseline = snap.get("baseline_total")
    connected = snap.get("connected_count")
    pending = snap.get("pending_count")
    page = snap.get("page") or 1
    filters = snap.get("filters") if isinstance(snap.get("filters"), dict) else {}
    parts = [f"You are viewing **Consumer Directory** as `{role}`."]
    parts.append(
        f"Table is on page {page} showing **{_fmt_num(displayed)} visible row(s)** out of "
        f"**{_fmt_num(matching)} matching account(s)** (circle baseline: {_fmt_num(baseline)} total, "
        f"{_fmt_num(connected)} CONNECTED, {_fmt_num(pending)} PENDING_POLE_ALLOCATION)."
    )
    if filters:
        f_txt = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, "", "ALL"))
        if f_txt:
            parts.append(f"Active filters: {f_txt}.")
    if snap.get("selected_consumer_id"):
        parts.append(f"Selected consumer account: `{snap['selected_consumer_id']}`.")
    return " ".join(parts)


def _explain_auditor_special(snap: Dict[str, Any], tab: str, role: str, scope: str) -> str:
    if tab == "governance":
        sync = snap.get("governance_sync") if isinstance(snap.get("governance_sync"), dict) else {}
        parts = [
            f"You are viewing **Access Governance** as `{role}` (scope: `{scope}`), showing RBAC security invariants: "
            "HMAC-SHA256 JWT enforcement, fail-closed division isolation, read-only gateway policy, and INSERT-only audit immutability."
        ]
        if sync:
            if sync.get("action_check"):
                parts.append(
                    f"Latest synchronized permission check: action=`{sync['action_check']}`, write_permitted={sync.get('write_permitted', False)}."
                )
            elif sync.get("total_queries") is not None:
                parts.append(
                    f"Synchronized audit counts: total={_fmt_num(sync.get('total_queries'))}, "
                    f"success={_fmt_num(sync.get('success_count'))}, denied={_fmt_num(sync.get('denied_count'))}, failed={_fmt_num(sync.get('failed_count'))}."
                )
        return " ".join(parts)

    # provenance
    schemas = snap.get("schemas") if isinstance(snap.get("schemas"), list) else []
    selected_schema = snap.get("selected_schema")
    total_records = snap.get("total_records")
    parts = [f"You are viewing **Data Provenance** as `{role}` (PostgreSQL logical schemas, tier: SYNTHETIC_CALIBRATED_DEMO)."]
    if schemas:
        summary_list = ", ".join(
            f"{s.get('schema_name')} ({s.get('tables_count', '?')} tables, {_fmt_num(s.get('total_records'))} rows)"
            for s in schemas
            if isinstance(s, dict)
        )
        if summary_list:
            parts.append(f"Loaded schemas: {summary_list}.")
    if total_records is not None:
        parts.append(f"Combined tracked records across schemas: **{_fmt_num(total_records)}**.")
    if selected_schema:
        parts.append(f"Currently inspected schema card: `{selected_schema}`.")
    return " ".join(parts)


def build_workspace_explanation(
    user_query: str,
    user_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Construct an accurate, non-mutating explanation of the active visible workspace."""
    ctx = user_context or {}
    role = str(ctx.get("user_role") or ctx.get("role") or "control_room").lower()
    scope = str(ctx.get("division_scope") or ctx.get("division") or "ALL")
    default_tab = {
        "control_room": "console",
        "field_engineer": "overview",
        "customer_service": "lookup",
        "auditor": "audit_log",
    }.get(role, "console")
    tab = str(ctx.get("active_tab") or default_tab).lower()
    meta = FEATURE_DESCRIPTIONS.get((role, tab), {
        "name": tab.replace("_", " ").title(),
        "purpose": "Current read-only operational workspace view.",
    })
    snap = ctx.get("workspace_snapshot") if isinstance(ctx.get("workspace_snapshot"), dict) else {}

    if snap.get("stale"):
        return (
            f"You are on **{meta['name']}** (`{role}`, scope `{scope}`), but the attached workspace snapshot is "
            f"stale or mismatched ({snap.get('stale_reason', 'context mismatch')}). Refresh the view or ask again "
            "once the current tab finishes updating so no stale numbers are reported."
        )

    if snap.get("loading") is True:
        return (
            f"You are viewing **{meta['name']}** (`{role}`, scope `{scope}` — {meta['purpose']}). "
            "This section is currently **loading** data from the backend, so live figures are not yet available."
        )

    if snap.get("error"):
        return (
            f"You are viewing **{meta['name']}** (`{role}`, scope `{scope}`). "
            f"Live data for this section is currently **unavailable** ({snap.get('error')}), so no numbers can be reported from it."
        )

    if not snap:
        base_msg = (
            f"You are viewing **{meta['name']}** (`{role}`, scope `{scope}`): {meta['purpose']} "
            "Detailed on-screen widget metrics were not attached in this request snapshot, so only verified view scope is reported."
        )
        if re.search(r"\b(?:failed\s+and\s+den(?:y|ied)|den(?:y|ied)\s+and\s+failed)\b", user_query or "", re.IGNORECASE):
            base_msg += (
                " Status distinction: **DENIED / DENY** means gateway RBAC or division-scope policy intentionally blocked an unauthorized action, "
                "whereas **FAILED** indicates a technical/execution or planner error."
            )
        return base_msg

    if tab == "dashboard":
        return _explain_dashboard(snap, scope, role)
    if tab in ("console", "overview", "gis"):
        if re.search(r"\b(?:blue|red|amber|green|purple|legend|symbology|marks?\s+visible|stars?|dots?)\b", user_query or "", re.IGNORECASE):
            from backend.app.gateway.semantic_engine import explain_map_legend
            return explain_map_legend(user_query, ctx)
        return _explain_console_or_gis(snap, tab, role, scope)
    if tab in ("topology", "supplypath"):
        return _explain_topology(snap, tab, role, scope)
    if tab in ("audit", "audit_log"):
        return _explain_audit(snap, tab, role, scope)
    if tab == "workorders":
        return _explain_workorders(snap, role, scope)
    if tab in ("lookup", "complaints", "connections"):
        return _explain_customer_service(snap, tab, role, scope)
    if tab in ("governance", "provenance"):
        return _explain_auditor_special(snap, tab, role, scope)

    return f"You are viewing **{meta['name']}** (`{role}`, scope `{scope}`): {meta['purpose']}"


# -----------------------------------------------------------------------------
# Canonical 19-Feature Navigation Catalog & Resolver
# -----------------------------------------------------------------------------

_ROLE_LANDING_TAB: Dict[str, str] = {
    "control_room": "console",
    "field_engineer": "overview",
    "customer_service": "lookup",
    "auditor": "audit_log",
}

_ROLE_PROFILE_LABEL: Dict[str, str] = {
    "control_room": "Control Room Operator",
    "field_engineer": "Field Engineer (North / South)",
    "customer_service": "Customer Service Agent",
    "auditor": "Regulatory Auditor",
}

_ROLE_ALLOWED_TABS: Dict[str, tuple[str, ...]] = {
    "control_room": ("console", "dashboard", "topology", "audit"),
    "field_engineer": ("overview", "gis", "topology", "workorders"),
    "customer_service": ("lookup", "complaints", "connections", "supplypath"),
    "auditor": ("audit_log", "governance", "provenance"),
}

# Ordered longest/most-specific phrases first
_FEATURE_PHRASE_SPEC: tuple[tuple[str, Dict[str, str], str], ...] = (
    ("operational console", {"control_room": "console"}, "Operational Console"),
    ("grid dashboard", {"control_room": "dashboard"}, "Grid Dashboard"),
    ("topology explorer", {"control_room": "topology"}, "Topology Explorer"),
    ("governance & audit trace", {"control_room": "audit"}, "Governance & Audit Trace"),
    ("governance and audit trace", {"control_room": "audit"}, "Governance & Audit Trace"),
    ("audit trace", {"control_room": "audit", "auditor": "audit_log"}, "Governance & Audit Trace"),
    ("field overview", {"field_engineer": "overview"}, "Field Overview"),
    ("field dashboard", {"field_engineer": "overview"}, "Field Overview"),
    ("local gis", {"field_engineer": "gis"}, "Local GIS"),
    ("local map", {"field_engineer": "gis", "control_room": "console"}, "Local GIS"),
    ("asset topology", {"field_engineer": "topology"}, "Asset Topology"),
    ("work orders", {"field_engineer": "workorders"}, "Work Orders"),
    ("work order queue", {"field_engineer": "workorders"}, "Work Orders"),
    ("workorder", {"field_engineer": "workorders"}, "Work Orders"),
    ("customer lookup", {"customer_service": "lookup"}, "Customer Lookup"),
    ("consumer lookup", {"customer_service": "lookup"}, "Customer Lookup"),
    ("complaint history", {"customer_service": "complaints"}, "Complaint History"),
    ("complaint dockets", {"customer_service": "complaints"}, "Complaint History"),
    ("consumer directory", {"customer_service": "connections"}, "Consumer Directory"),
    ("customer directory", {"customer_service": "connections"}, "Consumer Directory"),
    ("service connections", {"customer_service": "connections"}, "Consumer Directory"),
    ("supply path", {"customer_service": "supplypath"}, "Supply Path"),
    ("supplypath", {"customer_service": "supplypath"}, "Supply Path"),
    ("audit overview", {"auditor": "audit_log"}, "Audit Overview"),
    ("access governance", {"auditor": "governance"}, "Access Governance"),
    ("data provenance", {"auditor": "provenance"}, "Data Provenance"),
    ("database provenance", {"auditor": "provenance"}, "Data Provenance"),
    ("schema provenance", {"auditor": "provenance"}, "Data Provenance"),
    ("gis map", {"field_engineer": "gis", "control_room": "console"}, "GIS Map"),
    ("audit log", {"control_room": "audit", "auditor": "audit_log"}, "Audit Trace"),
    ("audit logs", {"control_room": "audit", "auditor": "audit_log"}, "Audit Trace"),
    ("topology", {"control_room": "topology", "field_engineer": "topology"}, "Topology"),
    ("dashboard", {"control_room": "dashboard", "field_engineer": "overview", "auditor": "audit_log"}, "Dashboard"),
    ("overview", {"field_engineer": "overview", "auditor": "audit_log", "control_room": "dashboard"}, "Overview"),
    ("console", {"control_room": "console"}, "Operational Console"),
    ("complaints", {"customer_service": "complaints"}, "Complaint History"),
    ("directory", {"customer_service": "connections"}, "Consumer Directory"),
    ("lookup", {"customer_service": "lookup"}, "Customer Lookup"),
    ("governance", {"auditor": "governance", "control_room": "audit"}, "Governance"),
    ("provenance", {"auditor": "provenance"}, "Data Provenance"),
    ("audit", {"control_room": "audit", "auditor": "audit_log"}, "Audit Trace"),
    ("gis", {"field_engineer": "gis", "control_room": "console"}, "GIS"),
    ("tickets", {"field_engineer": "workorders"}, "Work Orders"),
    ("main page", {"control_room": "console", "field_engineer": "overview", "customer_service": "lookup", "auditor": "audit_log"}, "Main Page"),
    ("home page", {"control_room": "console", "field_engineer": "overview", "customer_service": "lookup", "auditor": "audit_log"}, "Main Page"),
    ("home", {"control_room": "console", "field_engineer": "overview", "customer_service": "lookup", "auditor": "audit_log"}, "Main Page"),
)

_LEADING_NAV_RX = re.compile(
    r"^\s*(?:(?:and|then)[,\s]+)*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:open|switch(?:\s+me)?\s+(?:over\s+)?to|go\s+to|take\s+me\s+(?:back\s+)?to|"
    r"navigate(?:\s+me)?\s+to|move\s+to|bring\s+up|return(?:\s+me)?\s+to|jump\s+to|visit|"
    r"show(?:\s+me)?(?:\s+(?:on|in))?(?:\s+the)?(?:\s+(?:page|tab|view|screen|section)\s+(?:where\s+i\s+can\s+(?:inspect|view|see|check|find|search|filter)|for|to|of))?)"
    r"\s*(?:the\s+)?",
    re.IGNORECASE,
)

_OPERATIONAL_ACTION_CONTINUATION_RX = re.compile(
    r"\b(?:select|filter|search|find|show|list|compare|explain|inspect|check|trace|why|how\s+many|count|high-priority|critical|open|active|failed|denied|around)\b|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b",
    re.IGNORECASE,
)


def resolve_navigation_target_by_id(
    target_tab: str,
    user_context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Resolve an explicit tab/feature identifier against the caller's role & active tab."""
    ctx = user_context or {}
    role = str(ctx.get("user_role") or ctx.get("role") or "control_room").lower()
    active_tab = str(ctx.get("active_tab") or "").lower()
    tab_norm = str(target_tab or "").strip().lower()
    if not tab_norm:
        return None
    allowed = _ROLE_ALLOWED_TABS.get(role, ())
    if tab_norm in allowed:
        desc = FEATURE_DESCRIPTIONS.get((role, tab_norm), {})
        label = desc.get("name") or tab_norm.replace("_", " ").title()
        if active_tab and active_tab == tab_norm:
            return {
                "status": "ALREADY_ACTIVE",
                "target_tab": tab_norm,
                "feature_id": f"{role}.{tab_norm}",
                "destination_label": label,
                "owner_profiles": [_ROLE_PROFILE_LABEL.get(role, role)],
                "remainder_query": "",
                "message": f"{label} is already open.",
            }
        return {
            "status": "MATCH",
            "target_tab": tab_norm,
            "feature_id": f"{role}.{tab_norm}",
            "destination_label": label,
            "owner_profiles": [_ROLE_PROFILE_LABEL.get(role, role)],
            "remainder_query": "",
            "message": f"{label} is now open.",
        }

    owners: List[str] = []
    dest_label = tab_norm.replace("_", " ").title()
    for (r_key, t_key), meta in FEATURE_DESCRIPTIONS.items():
        if t_key == tab_norm:
            owners.append(_ROLE_PROFILE_LABEL.get(r_key, r_key))
            dest_label = meta["name"]
    if owners:
        owners_str = ", ".join(dict.fromkeys(owners))
        return {
            "status": "CROSS_PROFILE",
            "target_tab": None,
            "feature_id": tab_norm,
            "destination_label": dest_label,
            "owner_profiles": owners,
            "remainder_query": "",
            "message": (
                f"**{dest_label}** is not part of the `{_ROLE_PROFILE_LABEL.get(role, role)}` profile; "
                f"it is available under: {owners_str}. Your current session and division scope remain unchanged."
            ),
        }
    return None


def resolve_navigation_request(
    user_query: str,
    user_context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Detect pure or compound natural-language UI navigation without misclassifying queries or writes."""
    q = (user_query or "").strip()
    if not q:
        return None
    q_low = q.lower()
    ctx = user_context or {}
    role = str(ctx.get("user_role") or ctx.get("role") or "control_room").lower()
    active_tab = str(ctx.get("active_tab") or "").lower()

    # Never treat conceptual definitions or breaker/grid write verbs as UI navigation
    has_explicit_entity_id = bool(_EXPLICIT_ENTITY_ID_RX.search(q))
    if re.search(r"\b(?:what\s+is|what\s+are|define|explain\s+this|what\s+am\s+i\s+looking\s+at)\b", q_low):
        return None
    if re.search(r"\b(?:open|close|switch|trip|energize)\s+(?:the\s+)?(?:breaker|switch|circuit|relay|transformer|feeder|pole|substation)\b", q_low):
        return None
    if re.search(r"\b(?:dispatch|assign|schedule|delete|drop|truncate|modify|update)\b", q_low):
        return None

    m_lead = _LEADING_NAV_RX.match(q)
    is_page_where = bool(re.search(r"\b(?:page|tab|view|screen|section)\s+(?:where|to\s+(?:inspect|check|view|see|find|manage))\b", q_low))
    if not m_lead and not is_page_where:
        return None

    # Notice bare "show me ..." without an explicit navigation verb/page word could be an operational list request ("show me active outages")
    starts_with_show = bool(re.match(r"^\s*(?:can you\s+)?show(?:\s+me)?\b", q_low)) and not is_page_where

    # If query contains an explicit entity ID/number, ONLY treat it as navigation if an explicit
    # non-"show" navigation command immediately names a known UI feature before any entity ID.
    if has_explicit_entity_id and (not m_lead or starts_with_show):
        return None

    tail = q[m_lead.end():].strip() if m_lead else q
    tail_low = tail.lower()

    # Handle ambiguous/unspecified navigation like "take me to another page" / "switch tab"
    if re.match(r"^(?:another|the\s+other|a\s+different|some|that)?\s*(?:page|tab|view|screen|section)\s*[.?!]*$", tail_low):
        opts = ", ".join(
            FEATURE_DESCRIPTIONS[(role, t)]["name"]
            for t in _ROLE_ALLOWED_TABS.get(role, ())
            if (role, t) in FEATURE_DESCRIPTIONS
        )
        return {
            "status": "AMBIGUOUS",
            "target_tab": None,
            "feature_id": None,
            "destination_label": None,
            "owner_profiles": [],
            "remainder_query": "",
            "message": f"Which page would you like to open? Available views in your profile: {opts}.",
        }

    # Try matching known feature phrases near the beginning of the navigation target clause
    matched_phrase: Optional[str] = None
    matched_spec: Optional[Dict[str, str]] = None
    matched_label: str = ""
    match_end_idx = 0

    for phrase, role_map, default_label in _FEATURE_PHRASE_SPEC:
        pat = re.compile(rf"^(?:the\s+)?{re.escape(phrase)}(?=\s|$|[,.?!;:])", re.IGNORECASE)
        m_ph = pat.match(tail)
        if m_ph:
            matched_phrase = phrase
            matched_spec = role_map
            matched_label = default_label
            match_end_idx = m_ph.end()
            break
        # Also allow "... where I can inspect <phrase>" style matches anywhere when explicit page/tab/nav verb is present
        if (not has_explicit_entity_id) and (is_page_where or re.match(r"^\s*(?:can you\s+|please\s+)?(?:take\s+me|switch|go|navigate|return)\b", q_low)):
            m_any = re.search(rf"\b{re.escape(phrase)}\b", tail, re.IGNORECASE)
            if m_any:
                matched_phrase = phrase
                matched_spec = role_map
                matched_label = default_label
                match_end_idx = m_any.end()
                break

    if not matched_spec:
        # Explicit nav verbs ("take me to", "switch to", "go to", "navigate to", "return to") with unrecognized destination -> clarify/abort safely
        if (not has_explicit_entity_id) and re.match(r"^\s*(?:can you\s+|please\s+)?(?:take\s+me\s+(?:back\s+)?to|switch\s+to|go\s+to|navigate\s+to|return\s+to)\b", q_low):
            opts = ", ".join(
                FEATURE_DESCRIPTIONS[(role, t)]["name"]
                for t in _ROLE_ALLOWED_TABS.get(role, ())
                if (role, t) in FEATURE_DESCRIPTIONS
            )
            return {
                "status": "AMBIGUOUS",
                "target_tab": None,
                "feature_id": None,
                "destination_label": None,
                "owner_profiles": [],
                "remainder_query": "",
                "message": f"I could not identify a matching view for '{tail.rstrip('.?! ')}'. Available views in your profile: {opts}.",
            }
        return None

    # Guard against bare "show me <operational query>" when the phrase is followed by an inline noun phrase like "complaints in Madhurawada" (operational query, not explicit nav)
    remainder_raw = tail[match_end_idx:].strip()
    remainder_clean = re.sub(r"^(?:\s*(?:page|tab|view|screen|section)\b)?\s*(?:[,;:]|\band\b|\bthen\b)?\s*", "", remainder_raw, flags=re.IGNORECASE).strip(" .?!,;")

    if starts_with_show and matched_phrase in ("complaints", "tickets", "audit", "audit log", "audit logs", "work orders", "dashboard", "topology", "governance", "provenance", "gis", "directory"):
        # Only navigate on bare "show me <single noun>" if NO locality/filter/id follows OR if user explicitly named the full feature title ("Governance & Audit Trace")
        has_separator = bool(re.match(r"^(?:\s*(?:page|tab|view|screen))?\s*(?:,|and\b|then\b)", remainder_raw, re.IGNORECASE))
        if remainder_clean and not has_separator:
            return None
        if matched_phrase in ("complaints", "tickets") and not remainder_clean and not is_page_where:
            # Bare "Show me complaints" without "page/tab/open/go to" -> operational complaint list + workspace sync!
            return None

    # Special guard: "Open work order ..." / "Show work order ..." (singular ID or specific filter without comma/and) is handled as operational inspection unless "work orders" tab explicitly requested
    if matched_phrase in ("work orders", "complaints") and remainder_clean and not _OPERATIONAL_ACTION_CONTINUATION_RX.search(remainder_clean):
        if re.match(r"^(?:for|about|in|with|on|from)\b", remainder_clean, re.IGNORECASE):
            return None

    # Resolve role ownership
    if role in matched_spec:
        target_tab = matched_spec[role]
        meta = FEATURE_DESCRIPTIONS.get((role, target_tab), {})
        label = meta.get("name") or matched_label
        # Pure navigation vs combined navigation + operational remainder
        has_op_remainder = bool(remainder_clean) and bool(_OPERATIONAL_ACTION_CONTINUATION_RX.search(remainder_clean))
        if has_op_remainder:
            return {
                "status": "MATCH",
                "target_tab": target_tab,
                "feature_id": f"{role}.{target_tab}",
                "destination_label": label,
                "owner_profiles": [_ROLE_PROFILE_LABEL.get(role, role)],
                "remainder_query": remainder_clean,
                "message": f"{label} is now open.",
            }
        if active_tab and active_tab == target_tab:
            return {
                "status": "ALREADY_ACTIVE",
                "target_tab": target_tab,
                "feature_id": f"{role}.{target_tab}",
                "destination_label": label,
                "owner_profiles": [_ROLE_PROFILE_LABEL.get(role, role)],
                "remainder_query": "",
                "message": f"{label} is already open.",
            }
        return {
            "status": "MATCH",
            "target_tab": target_tab,
            "feature_id": f"{role}.{target_tab}",
            "destination_label": label,
            "owner_profiles": [_ROLE_PROFILE_LABEL.get(role, role)],
            "remainder_query": "",
            "message": f"{label} is now open.",
        }

    # Requested feature belongs strictly to other profile(s)
    owners = [_ROLE_PROFILE_LABEL.get(r_k, r_k) for r_k in matched_spec.keys()]
    owners_unique = list(dict.fromkeys(owners))
    extra_hint = ""
    if role == "customer_service" and matched_phrase in ("topology", "topology explorer", "asset topology"):
        extra_hint = " Within Customer Service, you can open **Supply Path** (`supplypath`) for permitted consumer upstream continuity."
    return {
        "status": "CROSS_PROFILE",
        "target_tab": None,
        "feature_id": None,
        "destination_label": matched_label,
        "owner_profiles": owners_unique,
        "remainder_query": "",
        "message": (
            f"**{matched_label}** is not available under your `{_ROLE_PROFILE_LABEL.get(role, role)}` profile; "
            f"it is provided by: {', '.join(owners_unique)}. I cannot switch your profile or permissions automatically.{extra_hint}"
        ),
    }
