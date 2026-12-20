"""Read-only Pinterest Trends snapshots and complete source weeks."""

from datetime import date, timedelta
from itertools import zip_longest
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo
import math
import re

import research

DEFAULT_CALLS = 3
LISTS = ("growing", "monthly", "seasonal", "yearly")
SNAPSHOT = {"start_at": None, "end_at": None, "timezone": "unknown", "semantics": "snapshot"}
REGIONS = frozenset("""US CA DE FR ES IT DE+AT+CH GB+IE IT+ES+PT+GR+MT PL+RO+HU+SK+CZ SE+DK+FI+NO
NL+BE+LU AR BR CO MX MX+AR+CO+CL AU+NZ MY PH TH EG CR+DO+EC+GT+PE CY+CZ+GR+HU+MT+PL+RO+SK
TR KR AE+KW+QA+OM+BH+EG+IQ+DZ IL+NG+PK+ZA+TR+MA""".split())


def trends_plan(access, region, calls, topic):
    research.require(type(calls) is int and calls >= 0, "Provide a nonnegative Pinterest call limit.")
    market = (region or "US").strip().upper()
    status = "ready"
    if not access["ready"]:
        status = "configure_or_confirm_use"
    elif not calls:
        status = "limit_exhausted"
    elif market not in REGIONS:
        status = "unsupported_region"
    elif topic and ("," in topic or len(topic) > 100):
        status = "use_single_keyword"
    return {**access, "ready": status == "ready", "status": status, "region": market,
            "planned_attempts": min(calls, len(LISTS)) if status == "ready" else 0}


def weekly_indices(series, run, today):
    """Keep actual week-end labels. Never add, extrapolate or mix separately scaled series."""
    if not isinstance(series, dict):
        return {}
    zone = ZoneInfo(run["timezone"])
    first = research.timestamp(run["baseline_window"]["start_at"]).astimezone(zone).date()
    end = research.timestamp(run["requested_window"]["end_at"]).astimezone(zone).date()
    points = {}
    for key, value in series.items():
        try:
            day = date.fromisoformat(key)
        except (ValueError, TypeError):
            continue
        if (first + timedelta(days=6) <= day < min(today, end)
                and type(value) in (float, int) and 0 <= value <= 100):
            points[day.isoformat()] = value
    return dict(sorted(points.items()))


def trends(net, details, run, maximum):
    from broker_evidence import evidence

    market = details["region"]
    topic = run.get("topic")
    query = {"limit": min(50, maximum)}
    if topic:
        query["include_keywords"] = topic
    rows, searched, history, lists = {}, [], {}, []
    status = "unavailable"
    for category in LISTS[:min(maximum, details["planned_attempts"])]:
        path = f"/v5/trends/keywords/{market}/top/{category}"
        payload, status = net.request("pinterest", path, query=query)
        searched.append({"list": category, "seed": topic, "region": market, "status": status})
        if status != "ok":
            break
        if not isinstance(payload, dict) or not isinstance(payload.get("trends"), list):
            status = "unavailable"
            break
        retrieved = research.iso(net.clock())
        lists.append([])
        for rank, item in enumerate(payload["trends"][:query["limit"]], 1):
            term = item.get("keyword") if isinstance(item, dict) else None
            if not isinstance(term, str) or not term.strip() or len(term) > 200:
                continue
            term = " ".join(term.split())
            identity = f"{market}:{term.casefold()}"
            if identity in rows:
                history[identity]["ranks"][category] = rank
                continue
            lists[-1].append(identity)
            series = weekly_indices(item.get("time_series"), run, net.clock().date())
            history[identity] = {"ranks": {category: rank}, "weekly_index_by_end_date": series}
            measures = []
            for period in ("wow", "mom", "yoy"):
                value = item.get("pct_growth_" + period)
                if type(value) in (int, float) and -100 <= value <= 10001 and math.isfinite(value):
                    measures.append({"name": "pinterest_" + period, "kind": "range_lower" if value == 10001 else "derived",
                                     "value": 10000 if value == 10001 else value, "unit": "percent",
                                     "methodology": "Pinterest's latest published relative change. Absolute volumes unavailable.",
                                     "window": dict(SNAPSHOT)})
            link = "https://trends.pinterest.com/" + "?" + urlencode({"region": market, "term": term}, quote_via=quote)
            row = evidence(identity, link, term, f"Current {market} {category} list, position {rank}.",
                           "typed_search", run, retrieved, measures=measures)
            row["quality"] = "verified_official"
            rows[identity] = row
    # Interleave the distinct terms so the first list cannot crowd out later lists.
    ordered = [key for group in zip_longest(*lists) for key in group if key is not None][:maximum]
    return ([rows[key] for key in ordered], "partial" if rows else status, searched,
            {"topic": topic, "region": market}, {key: history[key] for key in ordered})


def pins(net, broker, details, run, maximum):
    from broker_evidence import count_measurements, evidence, field, in_window, monid_inputs, period_at, text

    topic = run.get("topic")
    seeds = [topic] if topic else (details.get("seeds") or [c["seeds"][0] for c in research.CATALOG["categories"]])
    rows, searched, seen = {}, [], set()
    status, cursor = "unavailable", None
    if broker == "monid":
        schema, status = net.pin_search_schema()
        if status != "ok":
            return [], status, [], {"topic": topic}
    for attempt in range(details.get("planned_data_calls", details["planned_attempts"])):
        if not topic and attempt >= len(seeds):
            break
        seed = topic or seeds[attempt]
        query = {"query": seed}
        if cursor:
            query["cursor"] = cursor
        if broker == "monid":
            properties = schema.get("properties", {})
            nested = properties.get("query", {})
            wrapped = isinstance(nested, dict) and "properties" in nested
            fields = [(("query",), seed)]
            if cursor:
                fields.append((("cursor",), cursor))
            values = monid_inputs(nested if wrapped else schema, fields, [])
            payload, status = net.monid_pin_search({"query": values} if wrapped else values)
        else:
            payload, status = net.treg_call("pinterest", query=query)
        searched.append({"seed": seed, "status": status})
        if status != "ok":
            break
        if not isinstance(payload, dict) or payload.get("success") is False or not isinstance(payload.get("pins"), list):
            status = "unavailable"
            break
        retrieved = research.iso(net.clock())
        for item in payload["pins"]:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id", ""))
            if not re.fullmatch("[1-9][0-9]{0,29}", pid) or pid in rows:
                continue
            raw_date = field(item, "created_at", "createdAt")
            published = period_at(raw_date, retrieved)
            if raw_date and not in_window(published, run["requested_window"]):
                continue
            summary = text(item.get("description"))
            title = text(item.get("title")) or summary
            if not title:
                continue
            metrics = count_measurements(item, {"Saves": ("save_count", "saveCount")})
            rows[pid] = evidence(pid, f"https://www.pinterest.com/pin/{pid}/", title,
                                 summary or title, "pin", run, retrieved, published, metrics)
            if len(rows) >= maximum:
                break
        if len(rows) >= maximum:
            break
        if topic:
            cursor = payload.get("cursor")
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 4096 or cursor in seen or not cursor.isprintable():
                break
            seen.add(cursor)
    return list(rows.values()), "partial" if rows else status, searched, {"topic": topic}
