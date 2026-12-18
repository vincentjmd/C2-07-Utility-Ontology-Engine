"""Structured natural-language range parsing and parameterized SQL predicate helpers.

Placed in schemas/ so repositories, gateway tools, and semantic engine share one pure,
acyclic layer without circular package imports.
"""

from __future__ import annotations

import calendar
from datetime import datetime, time, timedelta, timezone
import re
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field


IST_TZ = timezone(timedelta(hours=5, minutes=30))

RangeOperationLiteral = Literal[
    "count",
    "list",
    "comparison",
    "minimum",
    "maximum",
    "min_max",
    "distribution",
]


class SemanticRangeConstraint(BaseModel):
    """Structured representation of a range, extremum, or interval constraint."""

    model_config = ConfigDict(extra="ignore")

    range_kind: Optional[Literal["numeric", "datetime", "time_of_day", "unsupported"]] = None
    attribute: Optional[str] = None
    lower_bound: Optional[Any] = None
    upper_bound: Optional[Any] = None
    lower_inclusive: bool = True
    upper_inclusive: bool = True
    unit: Optional[str] = None
    timezone: str = "Asia/Kolkata"
    operation: Optional[RangeOperationLiteral] = None
    is_conceptual_normal_range: bool = False
    is_range_ambiguous: bool = False
    ambiguity_reason: Optional[str] = None
    clarification_question: Optional[str] = None
    unsupported_reason: Optional[str] = None
    comparison_ranges: List[Dict[str, Any]] = Field(default_factory=list)


SUPPORTED_RANGE_ATTRIBUTES: Dict[str, Dict[str, Tuple[str, Optional[str]]]] = {
    "transformer": {
        "capacity_kva": ("numeric", "kVA"),
        "source_updated_at": ("datetime", "IST"),
    },
    "consumer": {
        "sanctioned_load_kw": ("numeric", "kW"),
        "source_updated_at": ("datetime", "IST"),
    },
    "outage": {
        "outage_start_at": ("datetime", "IST"),
        "restoration_at": ("datetime", "IST"),
        "source_updated_at": ("datetime", "IST"),
    },
    "complaint": {
        "complaint_created_at": ("datetime", "IST"),
        "complaint_updated_at": ("datetime", "IST"),
    },
    "work_order": {
        "source_updated_at": ("datetime", "IST"),
    },
    "feeder": {
        "operating_voltage_kv": ("numeric", "kV"),
        "max_capacity_amps": ("numeric", "A"),
        "source_updated_at": ("datetime", "IST"),
    },
    "substation": {
        "voltage_kv": ("numeric", "kV"),
        "capacity_mva": ("numeric", "MVA"),
        "source_updated_at": ("datetime", "IST"),
    },
    "pole": {
        "source_updated_at": ("datetime", "IST"),
    },
    "audit_log": {
        "retrieved_at": ("datetime", "IST"),
        "total_execution_time_ms": ("numeric", "ms"),
    },
}

ALLOWED_RANGE_SQL_COLUMNS = frozenset({
    "t.capacity_kva",
    "capacity_kva",
    "c.sanctioned_load_kw",
    "sanctioned_load_kw",
    "s.voltage_kv",
    "s.capacity_mva",
    "f.operating_voltage_kv",
    "f.max_capacity_amps",
    "o.outage_start_at",
    "o.restoration_at",
    "outage_start_at",
    "restoration_at",
    "c.complaint_created_at",
    "c.complaint_updated_at",
    "w.source_updated_at",
    "retrieved_at",
    "total_execution_time_ms",
    "source_updated_at",
})

_UNSUPPORTED_ATTRIBUTE_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (
        re.compile(r"\b(?:oil|winding|core|ambient|transformer)\s+temp(?:erature)?s?\b|\btemperatures?\b|\bdegrees?\s*(?:celsius|c|f)?\b", re.I),
        "Equipment temperature telemetry (e.g. oil/winding temperature) is not stored in this read-only utility schema.",
    ),
    (
        re.compile(r"\b(?:monthly\s+bill|bill\s+amount|billing\s+amount|tariff\s+(?:amount|rate)|arrears|dues|payment\s+amount|rupees|inr)\b", re.I),
        "Consumer billing amounts, tariffs, and payment arrears are not stored in cis.consumer (available numeric consumer attribute: sanctioned_load_kw).",
    ),
    (
        re.compile(r"\b(?:pole\s+height|height|weight|age|install(?:ation)?\s+(?:year|date)|manufacturer|make|model\s+year)\b", re.I),
        "Asset physical height, weight, age, and manufacturer fields are not modeled in network_gis tables (transformer supports capacity_kva; substation supports voltage_kv and capacity_mva).",
    ),
    (
        re.compile(r"\b(?:live\s+(?:load|current|voltage|amps)|phase\s+current|power\s+factor|harmonic|thd|frequency|hz)\b", re.I),
        "Live SCADA electrical measurements (real-time current, voltage, power factor, frequency) are unavailable in this Phase 1 read-only snapshot.",
    ),
    (
        re.compile(r"\b(?:outage\s+duration|duration\s+(?:in\s+)?(?:hours|minutes|mins)|downtime)\b", re.I),
        "Precomputed outage duration buckets are not stored directly; outages expose outage_start_at and restoration_at timestamps.",
    ),
    (
        re.compile(r"\b(?:load\s+factor|peak\s+demand\s+ratio|billing\s+cycle\s+days)\b", re.I),
        "Computed consumer demand ratios and billing-cycle lengths are not present in this schema.",
    ),
)

_MONTHS: Dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_UNIT_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bkva\b", re.I), "kVA"),
    (re.compile(r"\bkw\b", re.I), "kW"),
    (re.compile(r"\bmva\b", re.I), "MVA"),
    (re.compile(r"\bkv\b", re.I), "kV"),
    (re.compile(r"\b(?:amps?|amperes?)\b", re.I), "A"),
    (re.compile(r"\b(?:ms|milliseconds?)\b", re.I), "ms"),
    (re.compile(r"\b(?:minutes?|mins?)\b", re.I), "min"),
    (re.compile(r"\b(?:hours?|hrs?)\b", re.I), "hours"),
    (re.compile(r"\bdays?\b", re.I), "days"),
)


def parse_iso_datetime(val: Any, default_tz: timezone = IST_TZ) -> Optional[datetime]:
    """Parse an ISO date or datetime string into a timezone-aware datetime."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=default_tz)
    s = str(val).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=default_tz)
        return dt
    except ValueError:
        return None


def parse_hhmm_time(val: Any) -> Optional[time]:
    """Parse 'HH:MM' or '10 AM'/'2:30 PM' into a naive time object."""
    if val is None:
        return None
    s = str(val).strip()
    m24 = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m24:
        hh, mm, ss = int(m24.group(1)), int(m24.group(2)), int(m24.group(3) or 0)
        if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
            return time(hh, mm, ss)
    m12 = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", s, re.I)
    if m12:
        hh = int(m12.group(1))
        mm = int(m12.group(2) or 0)
        ap = m12.group(3).lower()
        if 1 <= hh <= 12 and 0 <= mm <= 59:
            if ap == "pm" and hh != 12:
                hh += 12
            elif ap == "am" and hh == 12:
                hh = 0
            return time(hh, mm, 0)
    return None


def build_sql_range_clauses(
    col_expr: str,
    *,
    kind: Literal["numeric", "datetime", "time_of_day"],
    lower_bound: Any = None,
    upper_bound: Any = None,
    lower_inclusive: bool = True,
    upper_inclusive: bool = True,
    tz_name: str = "Asia/Kolkata",
    prefix: str = "rng",
) -> Tuple[List[str], Dict[str, Any]]:
    """Build parameterized SQL WHERE clauses and bind dicts for validated column expressions."""
    if col_expr not in ALLOWED_RANGE_SQL_COLUMNS:
        raise ValueError(f"Unsupported range column expression: {col_expr}")

    clauses: List[str] = []
    params: Dict[str, Any] = {}
    safe_tz = "UTC" if str(tz_name or "").upper() == "UTC" else "Asia/Kolkata"

    if kind == "numeric":
        if lower_bound is not None:
            op = ">=" if lower_inclusive else ">"
            clauses.append(f"{col_expr} {op} :{prefix}_min")
            params[f"{prefix}_min"] = float(lower_bound)
        if upper_bound is not None:
            op = "<=" if upper_inclusive else "<"
            clauses.append(f"{col_expr} {op} :{prefix}_max")
            params[f"{prefix}_max"] = float(upper_bound)

    elif kind == "datetime":
        default_tz = timezone.utc if safe_tz == "UTC" else IST_TZ
        if lower_bound is not None:
            dt_lo = parse_iso_datetime(lower_bound, default_tz=default_tz)
            if dt_lo is None:
                raise ValueError(f"Invalid start_date timestamp: {lower_bound!r}")
            op = ">=" if lower_inclusive else ">"
            clauses.append(f"{col_expr} {op} :{prefix}_start_dt")
            params[f"{prefix}_start_dt"] = dt_lo
        if upper_bound is not None:
            raw_hi = str(upper_bound).strip()
            dt_hi = parse_iso_datetime(raw_hi, default_tz=default_tz)
            if dt_hi is None:
                raise ValueError(f"Invalid end_date timestamp: {upper_bound!r}")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_hi) and upper_inclusive:
                dt_hi = dt_hi.replace(hour=23, minute=59, second=59, microsecond=999999)
            op = "<=" if upper_inclusive else "<"
            clauses.append(f"{col_expr} {op} :{prefix}_end_dt")
            params[f"{prefix}_end_dt"] = dt_hi

    elif kind == "time_of_day":
        params[f"{prefix}_tz"] = safe_tz
        t_lo = parse_hhmm_time(lower_bound)
        t_hi = parse_hhmm_time(upper_bound)
        if t_lo is not None:
            op = ">=" if lower_inclusive else ">"
            clauses.append(
                f"({col_expr} AT TIME ZONE :{prefix}_tz)::time {op} "
                f"make_time(CAST(:{prefix}_lo_h AS int), CAST(:{prefix}_lo_m AS int), 0)"
            )
            params[f"{prefix}_lo_h"] = t_lo.hour
            params[f"{prefix}_lo_m"] = t_lo.minute
        if t_hi is not None:
            op = "<=" if upper_inclusive else "<"
            clauses.append(
                f"({col_expr} AT TIME ZONE :{prefix}_tz)::time {op} "
                f"make_time(CAST(:{prefix}_hi_h AS int), CAST(:{prefix}_hi_m AS int), 0)"
            )
            params[f"{prefix}_hi_h"] = t_hi.hour
            params[f"{prefix}_hi_m"] = t_hi.minute

    return clauses, params


def _strip_non_range_tokens(text: str) -> str:
    """Mask IDs and nominal class labels (33/11kV, TR-0091) so they aren't parsed as filter bounds."""
    s = re.sub(
        r"\b(?:CONS|DTS|TR|FDR|SUB|POL|OUT|WO|CMP|REQ)-[A-Z0-9-]+\b|\bP-\d+\b|\b[0-9a-f]{8}-[0-9a-f-]{27}\b",
        " _ENT_ ",
        text,
        flags=re.I,
    )
    s = re.sub(r"\b(?:33/11|11)\s*kv(?=\s+(?:primary\s+)?(?:feeders?|substations?|lines?|trunk))\b", " _NOM_KV_ ", s, flags=re.I)
    return s


def _detect_unit(text: str) -> Optional[str]:
    for rx, canonical in _UNIT_PATTERNS:
        if rx.search(text):
            return canonical
    return None


def _detect_entity_and_attribute(
    q_low: str,
    user_context: Optional[Dict[str, Any]] = None,
    unit: Optional[str] = None,
    is_temporal: bool = False,
) -> Tuple[Optional[str], Optional[str], bool]:
    """Determine (entity_type, attribute, entity_explicitly_known) without inventing fields."""
    active_tab = str((user_context or {}).get("active_tab") or "").lower()

    if re.search(r"\b(?:consumers?|customers?|accounts?|subscribers?|sanctioned\s+(?:loads?|demands?))\b", q_low):
        attr = "source_updated_at" if (is_temporal and "load" not in q_low and "demand" not in q_low and unit != "kW") else "sanctioned_load_kw"
        if "updated" in q_low or "modified" in q_low:
            attr = "source_updated_at"
        return "consumer", attr, True

    if re.search(r"\b(?:transformers?|dts)\b", q_low):
        if is_temporal and "kva" not in q_low and "capacity" not in q_low:
            return "transformer", "source_updated_at", True
        return "transformer", "capacity_kva", True

    if re.search(r"\b(?:complaints?|grievances?|dockets?)\b", q_low):
        attr = "complaint_updated_at" if "updated" in q_low else "complaint_created_at"
        return "complaint", attr, True

    if re.search(r"\b(?:work\s*orders?|tickets?|dispatches?|repair\s+orders?)\b", q_low):
        return "work_order", "source_updated_at", True

    if re.search(r"\b(?:outages?|power\s+cuts?|power\s+disruptions?|blackouts?|interruptions?|restorations?)\b", q_low):
        attr = "restoration_at" if re.search(r"\brestor(?:ed|ation)\b", q_low) and "start" not in q_low else "outage_start_at"
        return "outage", attr, True

    if re.search(r"\b(?:audit(?:\s+logs?)?|requests?|queries|executions?|latenc(?:y|ies))\b", q_low) and any(
        k in q_low for k in ("audit", "execution", "latency", "ms", "millisecond", "retrieved", "denied", "failed")
    ):
        attr = "total_execution_time_ms" if (unit == "ms" or any(k in q_low for k in ("time", "latency", "duration", "ms"))) and not is_temporal else "retrieved_at"
        return "audit_log", attr, True

    if re.search(r"\b(?:substations?)\b", q_low):
        if unit == "MVA" or "mva" in q_low or "capacity" in q_low:
            return "substation", "capacity_mva", True
        if is_temporal:
            return "substation", "source_updated_at", True
        return "substation", "voltage_kv", True

    if re.search(r"\b(?:feeders?)\b", q_low):
        if unit == "A" or "amp" in q_low or "capacity" in q_low:
            return "feeder", "max_capacity_amps", True
        if is_temporal:
            return "feeder", "source_updated_at", True
        return "feeder", "operating_voltage_kv", True

    if re.search(r"\bpoles?\b", q_low):
        return ("pole", "source_updated_at" if is_temporal else None, True)

    if unit == "kVA":
        return "transformer", "capacity_kva", True
    if unit == "kW":
        return "consumer", "sanctioned_load_kw", True
    if unit == "ms":
        return "audit_log", "total_execution_time_ms", True

    if active_tab in ("connections", "lookup") and not is_temporal:
        return "consumer", "sanctioned_load_kw", True
    if active_tab == "complaints":
        return "complaint", "complaint_created_at", True
    if active_tab == "workorders":
        return "work_order", "source_updated_at", True
    if active_tab in ("audit", "audit_log"):
        return "audit_log", ("retrieved_at" if is_temporal else "total_execution_time_ms"), True

    return None, None, False


def _detect_operation(q_low: str) -> RangeOperationLiteral:
    has_min = bool(re.search(r"\b(?:minimum|min|lowest|smallest|earliest|oldest)\b", q_low))
    has_max = bool(re.search(r"\b(?:maximum|max|highest|largest|latest|newest)\b", q_low))
    if has_min and has_max:
        return "min_max"
    if has_min and not re.search(r"\bminimum\s+of\s+\d", q_low):
        return "minimum"
    if has_max and not re.search(r"\bmaximum\s+of\s+\d", q_low):
        return "maximum"
    if re.search(r"\b(?:compare|versus|vs\.?|side\s+by\s+side)\b", q_low) and re.search(r"\b(?:range|bucket|interval|each|between|below|above|under|over|month)\b", q_low):
        return "comparison"
    if (
        re.search(
            r"\b(?:distribution(?!\s+(?:transformers?|substations?|feeders?|poles?|systems?|networks?|grid))|histogram|breakdown\s+across|spread|tier)\b",
            q_low,
        )
        or re.search(r"\binto\s+each\s+range\b", q_low)
    ):
        return "distribution"
    if re.search(r"\b(?:how\s+many|count|number\s+of|total)\b", q_low):
        return "count"
    return "list"


def _parse_single_date(text: str, default_year: int) -> Optional[datetime.date]:
    s = text.strip().rstrip(".,?!;")
    m_iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).date()
        except ValueError:
            return None
    m_mdy = re.fullmatch(r"([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?", s, re.I)
    if m_mdy:
        mo = _MONTHS.get(m_mdy.group(1).lower())
        if mo:
            yr = int(m_mdy.group(3)) if m_mdy.group(3) else default_year
            try:
                return datetime(yr, mo, int(m_mdy.group(2))).date()
            except ValueError:
                return None
    m_dmy = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)(?:,?\s*(\d{4}))?", s, re.I)
    if m_dmy:
        mo = _MONTHS.get(m_dmy.group(2).lower())
        if mo:
            yr = int(m_dmy.group(3)) if m_dmy.group(3) else default_year
            try:
                return datetime(yr, mo, int(m_dmy.group(1))).date()
            except ValueError:
                return None
    return None


def _parse_time_token(tok: str) -> Optional[str]:
    t = parse_hhmm_time(tok)
    if t is None:
        return None
    return f"{t.hour:02d}:{t.minute:02d}"


def _parse_date_intervals(q_low: str, ref_now: datetime) -> Optional[Tuple[str, Any, Any, bool, bool]]:
    """Extract (range_kind, lower, upper, lower_incl, upper_incl) for date/time expressions."""
    default_year = ref_now.year

    t_pat = r"\d{1,2}(?::\d{2})?\s*(?:am|pm)|\d{1,2}:\d{2}"
    m_tod_between = re.search(rf"\b(?:between|from)\s+({t_pat})\s+(?:and|to|through|until|till|-|–)\s+({t_pat})\b", q_low, re.I)
    if m_tod_between:
        t1 = _parse_time_token(m_tod_between.group(1))
        t2 = _parse_time_token(m_tod_between.group(2))
        if t1 and t2:
            strictly = "strictly between" in q_low or "excluding endpoints" in q_low
            return ("time_of_day", t1, t2, not strictly, not strictly)

    m_tod_single = re.search(rf"\b(after|before|since|until|from|at\s+or\s+after|on\s+or\s+after)\s+({t_pat})\b", q_low, re.I)
    if m_tod_single:
        prep = m_tod_single.group(1).lower()
        t_val = _parse_time_token(m_tod_single.group(2))
        if t_val:
            if prep in ("after", "since", "from", "at or after", "on or after"):
                return ("time_of_day", t_val, None, prep != "after", True)
            if prep in ("before", "until"):
                return ("time_of_day", None, t_val, True, prep != "before")

    month_rx = "|".join(_MONTHS.keys())
    m_begin_month = re.search(
        rf"\b(?:beginning|start)\s+of\s+({month_rx})(?:\s+(\d{{4}}))?\s+(?:until|to|through|till)\s+(?:the\s+)?end\s+of\s+(?:the\s+month|({month_rx}))\b",
        q_low,
        re.I,
    )
    if m_begin_month:
        m1 = _MONTHS[m_begin_month.group(1).lower()]
        yr = int(m_begin_month.group(2)) if m_begin_month.group(2) else default_year
        m2 = _MONTHS[m_begin_month.group(3).lower()] if m_begin_month.group(3) else m1
        yr2 = yr + 1 if m2 < m1 else yr
        last_day = calendar.monthrange(yr2, m2)[1]
        return ("datetime", f"{yr:04d}-{m1:02d}-01", f"{yr2:04d}-{m2:02d}-{last_day:02d}", True, True)

    m_rel = re.search(r"\b(?:within\s+the\s+|in\s+the\s+|for\s+the\s+|over\s+the\s+)?(?:last|past)\s+(\d{1,4})\s+(days?|hours?|weeks?)\b", q_low, re.I)
    if m_rel:
        n = int(m_rel.group(1))
        u = m_rel.group(2).lower()
        delta = timedelta(hours=n) if "hour" in u else (timedelta(weeks=n) if "week" in u else timedelta(days=n))
        lo = (ref_now - delta).isoformat()
        hi = ref_now.isoformat()
        return ("datetime", lo, hi, True, True)

    date_tok = rf"(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|(?:{month_rx})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{month_rx})(?:,?\s*\d{{4}})?)"
    m_dr = re.search(rf"\b(?:between|from)\s+({date_tok})\s+(?:and|to|through|until|till|[–—-])\s+({date_tok})\b", q_low, re.I)
    if not m_dr:
        m_dr = re.search(rf"({date_tok})\s*(?:[–—-]|\bto\b)\s*({date_tok})", q_low, re.I)
    if m_dr:
        d1 = _parse_single_date(m_dr.group(1), default_year)
        d2 = _parse_single_date(m_dr.group(2), default_year)
        if d1 and d2:
            strictly = "strictly between" in q_low or "excluding endpoints" in q_low
            return ("datetime", d1.isoformat(), d2.isoformat(), not strictly, not strictly)

    m_d_single_lo = re.search(rf"\b(on\s+or\s+after|after|since|from)\s+({date_tok})\b", q_low, re.I)
    m_d_single_hi = re.search(rf"\b(on\s+or\s+before|before|until|through|till)\s+({date_tok})\b", q_low, re.I)
    if m_d_single_lo or m_d_single_hi:
        lo_iso = None
        hi_iso = None
        lo_incl = True
        hi_incl = True
        if m_d_single_lo:
            d1 = _parse_single_date(m_d_single_lo.group(2), default_year)
            if d1:
                prep = m_d_single_lo.group(1).lower()
                if prep == "after":
                    lo_incl = False
                    lo_iso = datetime(d1.year, d1.month, d1.day, 23, 59, 59, 999999, tzinfo=IST_TZ).isoformat()
                else:
                    lo_incl = True
                    lo_iso = d1.isoformat()
        if m_d_single_hi:
            d2 = _parse_single_date(m_d_single_hi.group(2), default_year)
            if d2:
                prep = m_d_single_hi.group(1).lower()
                if prep == "before":
                    hi_incl = False
                    hi_iso = datetime(d2.year, d2.month, d2.day, 0, 0, 0, 0, tzinfo=IST_TZ).isoformat()
                else:
                    hi_incl = True
                    hi_iso = d2.isoformat()
        if lo_iso or hi_iso:
            return ("datetime", lo_iso, hi_iso, lo_incl, hi_incl)

    m_mo_only = re.search(rf"\b(?:in|during|for)\s+(?:the\s+month\s+of\s+)?({month_rx})(?:\s+(\d{{4}}))?\b", q_low, re.I)
    if m_mo_only:
        mo = _MONTHS[m_mo_only.group(1).lower()]
        yr = int(m_mo_only.group(2)) if m_mo_only.group(2) else default_year
        last_day = calendar.monthrange(yr, mo)[1]
        return ("datetime", f"{yr:04d}-{mo:02d}-01", f"{yr:04d}-{mo:02d}-{last_day:02d}", True, True)

    return None


def _parse_numeric_bounds_fragment(frag: str) -> Optional[Tuple[Optional[float], Optional[float], bool, bool]]:
    """Parse inclusive & exclusive numeric bounds from a masked text fragment."""
    num_pat = r"(-?\d+(?:\.\d+)?)"
    u_opt = r"(?:\s*(?:kva|kw|kv|mva|amps?|amperes?|ms|milliseconds?))?"

    m_btw = re.search(
        rf"\b(strictly\s+between|between|from)\s+{num_pat}{u_opt}\s+(?:and|to|through|until|[–—-])\s+{num_pat}{u_opt}",
        frag,
        re.I,
    )
    if m_btw:
        strict = "strictly" in m_btw.group(1).lower() or "excluding endpoints" in frag.lower() or "exclusive" in frag.lower()
        return (float(m_btw.group(2)), float(m_btw.group(3)), not strict, not strict)

    m_dash = re.search(rf"(?<![\w-])(\d+(?:\.\d+)?){u_opt}\s*(?:[–—-]|\bto\b)\s*(\d+(?:\.\d+)?){u_opt}(?![\w-])", frag, re.I)
    if m_dash:
        return (float(m_dash.group(1)), float(m_dash.group(2)), True, True)

    lo_val: Optional[float] = None
    hi_val: Optional[float] = None
    lo_incl = True
    hi_incl = True

    m_lo_incl = re.search(rf"(?:>=|\b(?:at\s+least|not\s+less\s+than|no\s+less\s+than|minimum\s+of))\s*{num_pat}", frag, re.I)
    m_lo_excl = re.search(rf"(?:(?<!<)>\s*(?!=)|\b(?:strictly\s+(?:above|greater\s+than|more\s+than)|greater\s+than|more\s+than|above|over|exceeding))\s*{num_pat}", frag, re.I)
    m_lo_suf = re.search(rf"{num_pat}{u_opt}\s+(?:or\s+more|and\s+above)\b", frag, re.I)
    if m_lo_incl:
        lo_val, lo_incl = float(m_lo_incl.group(1)), True
    elif m_lo_excl:
        lo_val, lo_incl = float(m_lo_excl.group(1)), False
    elif m_lo_suf:
        lo_val, lo_incl = float(m_lo_suf.group(1)), True

    m_hi_incl = re.search(rf"(?:<=|\b(?:at\s+most|up\s+to|not\s+more\s+than|no\s+more\s+than|maximum\s+of))\s*{num_pat}", frag, re.I)
    m_hi_excl = re.search(rf"(?:(?<!>)<\s*(?!=)|\b(?:strictly\s+(?:below|less\s+than)|less\s+than|below|under|fewer\s+than))\s*{num_pat}", frag, re.I)
    m_hi_suf = re.search(rf"{num_pat}{u_opt}\s+(?:or\s+less|and\s+below)\b", frag, re.I)
    if m_hi_incl:
        hi_val, hi_incl = float(m_hi_incl.group(1)), True
    elif m_hi_excl:
        hi_val, hi_incl = float(m_hi_excl.group(1)), False
    elif m_hi_suf:
        hi_val, hi_incl = float(m_hi_suf.group(1)), True

    if lo_val is not None or hi_val is not None:
        return (lo_val, hi_val, lo_incl, hi_incl)
    return None


def _parse_comparison_ranges(masked: str, q_low: str, ref_now: datetime) -> List[Dict[str, Any]]:
    """Split explicit comparison clauses like '<50 vs >=50' or 'October vs November' into sub-ranges."""
    if not re.search(r"\b(?:compare|versus|vs\.?)\b", q_low):
        return []
    parts = re.split(r"\b(?:vs\.?|versus|compared\s+(?:with|to)|and)\b", masked, flags=re.I)
    buckets: List[Dict[str, Any]] = []
    for part in parts:
        nb = _parse_numeric_bounds_fragment(part)
        if nb:
            lo, hi, li, ui = nb
            buckets.append({
                "label": part.strip(" .,?!"),
                "lower_bound": lo,
                "upper_bound": hi,
                "lower_inclusive": li,
                "upper_inclusive": ui,
            })
    if len(buckets) >= 2:
        return buckets[:3]

    month_rx = "|".join(_MONTHS.keys())
    months_found = re.findall(rf"\b({month_rx})\b", q_low, re.I)
    uniq_months: List[str] = []
    for m in months_found:
        ml = m.lower()
        if ml not in uniq_months:
            uniq_months.append(ml)
    if len(uniq_months) >= 2:
        yr = ref_now.year
        out_m: List[Dict[str, Any]] = []
        for ml in uniq_months[:3]:
            mo = _MONTHS[ml]
            ld = calendar.monthrange(yr, mo)[1]
            out_m.append({
                "label": ml.title(),
                "lower_bound": f"{yr:04d}-{mo:02d}-01",
                "upper_bound": f"{yr:04d}-{mo:02d}-{ld:02d}",
                "lower_inclusive": True,
                "upper_inclusive": True,
            })
        return out_m
    return []


def extract_range_constraint(
    query: str,
    user_context: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Optional[SemanticRangeConstraint]:
    """Extract structured range/interval/extremum constraints from natural language, or None if non-range."""
    q = (query or "").strip()
    if not q:
        return None
    q_low = q.lower()
    ref_now = now or datetime.now(IST_TZ)

    # 0. Distinguish conceptual questions asking what the normal/typical/observed range is
    is_conceptual = bool(
        re.search(
            r"\b(?:what\s+(?:is|are)|explain|describe|define)\b.*\b(?:normal|typical|standard|nominal|expected|usual|observed)\s+(?:operating\s+)?(?:[a-z]+\s+){0,2}range\b",
            q_low,
        )
        and not re.search(r"\b(?:how\s+many|count|find|list|show|filter|between\s+\d|above\s+\d|below\s+\d|greater\s+than\s+\d|less\s+than\s+\d)\b", q_low)
    )
    if is_conceptual:
        return SemanticRangeConstraint(
            range_kind=None,
            is_conceptual_normal_range=True,
        )

    if re.search(r"\b(?:top|latest|most\s+recent|last)\s+(?:\d+\s+)?(?:denied|failed|audit|record|request|candidate|row|entry|entries|one)\b", q_low) and not re.search(
        r"\b(?:days?|hours?|weeks?|between|from\s+\d|above|below|greater|less|minimum|maximum)\b", q_low
    ):
        return None

    unit = _detect_unit(q_low)
    masked = _strip_non_range_tokens(q)

    op = _detect_operation(q_low)
    tz = "UTC" if re.search(r"\butc\b", q_low) else "Asia/Kolkata"
    comp_buckets = _parse_comparison_ranges(masked, q_low, ref_now) if op in ("comparison", "distribution") else []
    date_res = None if comp_buckets else _parse_date_intervals(q_low, ref_now)
    num_res = None if (date_res or comp_buckets) else _parse_numeric_bounds_fragment(masked)

    has_deictic_range = bool(
        re.search(r"\b(?:between\s+(?:these|those)\s+(?:two\s+)?dates|within\s+(?:this|that)\s+range|in\s+(?:this|that)\s+range|between\s+[a-z]\s+and\s+[a-z]|between\s+x\s+and\s+y)\b", q_low)
    )
    has_range_intent = bool(
        date_res is not None
        or num_res is not None
        or comp_buckets
        or has_deictic_range
        or op in ("minimum", "maximum", "min_max", "distribution")
        or (op == "comparison" and "range" in q_low)
    )
    if not has_range_intent:
        return None

    entity_type, attr, entity_known = _detect_entity_and_attribute(q_low, user_context=user_context, unit=unit, is_temporal=bool(date_res is not None))

    for pat, reason in _UNSUPPORTED_ATTRIBUTE_PATTERNS:
        if pat.search(q_low):
            return SemanticRangeConstraint(
                range_kind="unsupported",
                attribute=attr,
                unit=unit,
                timezone=tz,
                operation=op,
                unsupported_reason=reason,
            )

    if has_deictic_range:
        prior_rf = ((user_context or {}).get("active_filters") or {}).get("range_filter")
        if isinstance(prior_rf, dict) and (prior_rf.get("lower_bound") is not None or prior_rf.get("upper_bound") is not None):
            return SemanticRangeConstraint(
                range_kind=prior_rf.get("range_kind"),
                attribute=attr or prior_rf.get("attribute"),
                lower_bound=prior_rf.get("lower_bound"),
                upper_bound=prior_rf.get("upper_bound"),
                lower_inclusive=bool(prior_rf.get("lower_inclusive", True)),
                upper_inclusive=bool(prior_rf.get("upper_inclusive", True)),
                unit=unit or prior_rf.get("unit"),
                timezone=prior_rf.get("timezone") or tz,
                operation=op,
            )
        return SemanticRangeConstraint(
            range_kind="datetime" if "date" in q_low else "numeric",
            attribute=attr,
            unit=unit,
            timezone=tz,
            operation=op,
            is_range_ambiguous=True,
            ambiguity_reason="deictic_or_placeholder_range_bounds",
            clarification_question=(
                "Please specify the exact numeric or date/time bounds for the range "
                "(for example: 'from November 1 to November 30' or 'between 25 and 100 kVA')."
            ),
        )

    if op == "comparison" and not comp_buckets and not date_res and not num_res:
        return SemanticRangeConstraint(
            range_kind="numeric",
            attribute=attr,
            unit=unit,
            timezone=tz,
            operation=op,
            is_range_ambiguous=True,
            ambiguity_reason="missing_comparison_buckets",
            clarification_question=(
                "Please specify the exact ranges or intervals you want to compare "
                "(for example: 'below 50 kW versus at least 50 kW' or 'October versus November')."
            ),
        )

    if num_res and not entity_known:
        return SemanticRangeConstraint(
            range_kind="numeric",
            attribute=None,
            lower_bound=num_res[0],
            upper_bound=num_res[1],
            lower_inclusive=num_res[2],
            upper_inclusive=num_res[3],
            unit=unit,
            timezone=tz,
            operation=op,
            is_range_ambiguous=True,
            ambiguity_reason="missing_entity_and_attribute_for_numeric_range",
            clarification_question=(
                "Which record type and unit should this numeric range filter use — for example, "
                "consumers by sanctioned load (kW), distribution transformers by capacity (kVA), or audit logs by execution time (ms)?"
            ),
        )

    if op in ("minimum", "maximum", "min_max") and not entity_known and not date_res and not num_res:
        return SemanticRangeConstraint(
            range_kind="numeric",
            attribute=None,
            unit=unit,
            timezone=tz,
            operation=op,
            is_range_ambiguous=True,
            ambiguity_reason="missing_entity_for_min_max",
            clarification_question=(
                "Which entity and attribute would you like the minimum and maximum for "
                "(for example: consumer sanctioned load in kW, transformer capacity in kVA, outage dates, or audit execution time)?"
            ),
        )

    if entity_type == "pole" and num_res:
        return SemanticRangeConstraint(
            range_kind="unsupported",
            attribute=None,
            unit=unit,
            timezone=tz,
            operation=op,
            unsupported_reason="Physical poles (network_gis.pole) have no modeled numeric capacity/height measurement; only coordinates and timestamps (source_updated_at) are stored.",
        )

    if date_res is not None:
        rk, lo, hi, li, ui = date_res
        if rk == "datetime" and lo and hi:
            d_lo = parse_iso_datetime(lo)
            d_hi = parse_iso_datetime(hi)
            if d_lo and d_hi and d_lo > d_hi:
                return SemanticRangeConstraint(
                    range_kind="datetime",
                    attribute=attr,
                    lower_bound=lo,
                    upper_bound=hi,
                    lower_inclusive=li,
                    upper_inclusive=ui,
                    timezone=tz,
                    operation=op,
                    is_range_ambiguous=True,
                    ambiguity_reason="inverted_date_interval",
                    clarification_question=f"The start date ({lo}) is after the end date ({hi}). Please provide a valid chronological interval.",
                )
        return SemanticRangeConstraint(
            range_kind=rk,
            attribute=attr,
            lower_bound=lo,
            upper_bound=hi,
            lower_inclusive=li,
            upper_inclusive=ui,
            unit=tz if rk == "time_of_day" else "IST",
            timezone=tz,
            operation=op,
            comparison_ranges=comp_buckets,
        )

    if num_res is not None:
        lo, hi, li, ui = num_res
        if lo is not None and hi is not None and (lo > hi or (lo == hi and (not li or not ui))):
            return SemanticRangeConstraint(
                range_kind="numeric",
                attribute=attr,
                lower_bound=lo,
                upper_bound=hi,
                lower_inclusive=li,
                upper_inclusive=ui,
                unit=unit,
                timezone=tz,
                operation=op,
                is_range_ambiguous=True,
                ambiguity_reason="empty_or_inverted_numeric_interval",
                clarification_question=f"The numeric range ({lo} to {hi}) is empty or inverted. Please provide a lower bound smaller than the upper bound.",
            )
        expected_unit = SUPPORTED_RANGE_ATTRIBUTES.get(entity_type or "", {}).get(attr or "", (None, None))[1]
        resolved_unit = unit or expected_unit
        return SemanticRangeConstraint(
            range_kind="numeric",
            attribute=attr,
            lower_bound=lo,
            upper_bound=hi,
            lower_inclusive=li,
            upper_inclusive=ui,
            unit=resolved_unit,
            timezone=tz,
            operation=op,
            comparison_ranges=comp_buckets,
        )

    rk_default = "datetime" if (
        attr in ("outage_start_at", "restoration_at", "complaint_created_at", "complaint_updated_at", "source_updated_at", "retrieved_at")
        or (comp_buckets and isinstance(comp_buckets[0].get("lower_bound"), str) and "-" in str(comp_buckets[0].get("lower_bound")))
    ) else "numeric"
    expected_unit = SUPPORTED_RANGE_ATTRIBUTES.get(entity_type or "", {}).get(attr or "", (None, None))[1]
    return SemanticRangeConstraint(
        range_kind=rk_default,
        attribute=attr,
        unit=unit or expected_unit,
        timezone=tz,
        operation=op,
        comparison_ranges=comp_buckets,
    )


def normalize_consumer_identifier(raw_val: str) -> Tuple[str, str]:
    """Normalize explicit/numeric consumer identifier per strict 5-tier precedence.

    Returns (tier, value):
      - ('EXACT', 'CONS-VSP-0000832') for canonical IDs, bare numeric IDs ('832'), or supported VSP suffixes
      - ('PREFIX', 'CONS-...') for incomplete non-numeric consumer prefixes
      - ('TEXT', raw_val) for free-text searches
    """
    s = (raw_val or "").strip()
    if not s:
        return ("TEXT", "")
    up = s.upper()
    if re.fullmatch(r"CONS-(?:EDGE-[A-Z0-9-]+|[A-Z]{2,5}-\d{7,})", up):
        return ("EXACT", up)
    m_short_vsp = re.fullmatch(r"(?:CONS-)?VSP-(\d{1,6})", up)
    if m_short_vsp:
        return ("EXACT", f"CONS-VSP-{m_short_vsp.group(1).zfill(7)}")
    if up.startswith("CONS-"):
        return ("PREFIX", up)
    # Short zero-prefixed digit fragments like "0001" or "001" represent ambiguous ID slices
    # rather than bare numeric consumer IDs ("832", "1832", "3671") or 5-7 digit canonical suffixes ("00001").
    if re.fullmatch(r"0\d{1,3}", s):
        return ("TEXT", s)
    if re.fullmatch(r"\d{1,7}", s):
        return ("EXACT", f"CONS-VSP-{s.zfill(7)}")
    return ("TEXT", s)


def format_bounds_label(
    *,
    kind: Optional[str],
    attribute: Optional[str] = None,
    lower_bound: Any = None,
    upper_bound: Any = None,
    lower_inclusive: bool = True,
    upper_inclusive: bool = True,
    unit: Optional[str] = None,
) -> str:
    """Human-readable label describing exact inclusive vs exclusive boundaries."""
    u = f" {unit}" if unit and kind == "numeric" else ""
    parts: List[str] = []
    if lower_bound is not None:
        sym = ">=" if lower_inclusive else ">"
        parts.append(f"{sym} {lower_bound}{u}")
    if upper_bound is not None:
        sym = "<=" if upper_inclusive else "<"
        parts.append(f"{sym} {upper_bound}{u}")
    if not parts:
        return f"{attribute or 'all records'}"
    prefix = f"{attribute}: " if attribute else ""
    return prefix + " AND ".join(parts)
