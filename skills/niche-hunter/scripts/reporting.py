"""One compact report model shared by Markdown, terminal and PDF outputs."""

from collections import Counter
import math
import re
import textwrap
from datetime import datetime, time, timedelta
from itertools import zip_longest
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

NAMES = {"tiktok": "TikTok", "reddit": "Reddit", "chatgpt": "ChatGPT / OpenAI Signals", "youtube": "YouTube",
         "app_store": "App Store", "google_trends": "Google Trends / Web Search", "meta": "Meta Ad Library",
         "hacker_news": "Hacker News", "x": "X", "instagram": "Instagram", "linkedin": "LinkedIn", "pinterest": "Pinterest"}
THEME = {"background": "#1D1E20", "surface": "#191C1E", "surface_alt": "#24282B",
         "border": "#3A4145", "text": "#F3F5F7", "muted": "#A3ABB0",
         "accent": "#01A4FE", "cyan": "#5FCCE9", "teal": "#22C6AB",
         "lime": "#B6D46A", "positive": "#28D59C", "negative": "#F27870"}
LABELS = {"signal": "Signal", "data": "Observed data", "overall": "Overall", "suggestions": "Next steps",
          "ideas": "Product ideas", "requested": "Requested", "coverage": "Coverage",
          "unknown": "Unknown", "pending": "Analysis pending.", "end_exclusive": "end exclusive",
          "proposed": "Proposed channel",
          "sample": "Sample", "shown": "shown", "sample_unknown": "No sample available",
          "pins": "pins", "items": "records", "posts": "posts", "threads": "threads", "videos": "videos",
          "comments": "comments", "ads": "ads", "pages": "identified advertiser pages",
          "listings": "store listings", "reviews": "reviews", "topics": "topics", "queries": "query terms",
          "suggestions_count": "suggestions", "hashtags": "hashtags", "sounds": "sounds",
          "limited": "Record limit reached", "sample_months": "months",
          "share_basis": "Estimated share of monthly ChatGPT messages. The table omits message counts. Changes are in percentage points.",
          "index_basis": "Top uses 0–100 within one seed, market and period. 100 marks the leading related query. Search totals are unavailable.",
          "growth_basis": "Google reports growth against the preceding comparable period without absolute volumes.",
          "rss_basis": "Each + value is a lower bound. The feed does not specify the counting period.",
          "tok_basis": "TokConnect estimates seven-day popularity. Exact search counts are unverified.",
          "score_basis": "Reddit scores are current platform scores. Exact vote totals are unavailable.",
          "rank_basis": "Rank 1 leads the current list. Positions do not measure volume.",
          "app_basis": "Ratings cover the storefront listing. Written reviews form a separate sample.",
          "ads_basis": "Starts count ads in the sample. Ad performance and audience size are unknown.",
          "sample_change": "Sample change", "prior": "Prior", "new": "New in sample",
          "unique": "unique before merge limit", "overlap": "repeat deliveries", "retained": "retained",
          "native": "Direct or import",
          "pinterest_wow": "Week over week", "pinterest_mom": "Month over month", "pinterest_yoy": "Year over year",
          "weekly_index": "Weekly index", "week_end": "week ending",
          "weekly_basis": "Weekly readings use a separate 0–100 scale per term, relative to its annual peak.",
          "saves_snapshot": "Saves now", "undated": "Undated snapshot",
          "pins_basis": "Pin search samples content. Search volume and location are unavailable for pins.",
          "pinterest_basis": "Pinterest reports the latest changes against the preceding week, month or year. Absolute search volumes are unavailable.",
          "views_snapshot": "Views now", "comments_snapshot": "Comments now", "replies_snapshot": "Replies now",
          "reposts_snapshot": "Reposts now", "reactions_snapshot": "Reactions now",
          "reddit_score": "Post or comment score now", "trend_rank": "Trend position now",
          "supplier_popularity": "7-day popularity estimate (TokConnect)", "matched_videos": "Matched videos now",
          "share": "Topic share", "trends_index": "Trends Top index", "trends_growth": "Trends Rising",
          "trends_breakout": "Trends Breakout", "likes_snapshot": "Likes (current snapshot)",
          "comments_window": "Comments: requested interval", "no_comments": "No dated comments collected",
          "trends_seed": "Trends seed", "retained_comments": "Retained comments",
          "scope_target": "Selected ID",
          "x_api_credits": "Uses X API credits", "reddit_threads_sampled": "Threads with retained comments",
          "comment_videos": "Videos with retained comments", "research_first": "Research first",
          "cited_comments": "Cited comments", "cited_videos": "Videos with cited comments",
          "month_change": "Change vs prior month (pp)", "current_snapshot": "Current snapshot",
          "app_list_price": "List price", "app_rating": "Rating", "app_rating_count": "Ratings",
          "app_chart_position": "Top Free position", "app_review_rating": "Review rating",
          "app_review_sample": "Written reviews in sample", "app_review_depth": "Some feeds did not reach the start of the window",
          "app_review_unavailable": "Some review feeds were unavailable",
          "hn_points": "Points (snapshot)", "hn_comment_count": "Comments (snapshot)",
          "trends_rss_traffic": "Searches (published bucket)",
          "trend_hunt": "Trend Hunt", "collection_scope": "Collection scope", "scope_topic": "Topic",
          "scope_region": "Region", "scope_broad": "Broad sample", "scope_queries": "Search inputs",
          "scope_top_free": "Top Free", "scope_signals": "Monthly topic shares",
          "scope_rss": "Trending Now feed", "scope_unsupported": "Unsupported filters",
          "scope_requested_region": "Requested region", "reddit_sample_posts": "Posts in sample",
          "reddit_prior_posts": "Prior-window posts", "reddit_sample_depth": "Page did not reach the start of the window",
          "reddit_no_comments": "No comments sampled"}


def compact(value, limit=420):
    value = " ".join(re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", str(value)).split())
    return value if len(value) <= limit else value[:limit - 3].rsplit(" ", 1)[0] + "..."


def validate_presentation(analysis, result):
    presentation = analysis.get("presentation")
    trend_hunt = result.get("run", {}).get("hunt_mode") == "trend_hunt"
    if presentation is None:
        if trend_hunt:
            raise ValueError("Trend Hunt needs a conclusion for every selected provider")
        return
    if not isinstance(presentation, dict):
        raise ValueError("presentation must be an object")
    if "title" in presentation and not isinstance(presentation["title"], str):
        raise ValueError("Report title must be text")
    labels = presentation.get("labels", {})
    if not isinstance(labels, dict) or not all(key in LABELS and isinstance(value, str) and value.strip()
                                               for key, value in labels.items()):
        raise ValueError("Presentation labels must translate the supported report labels")
    providers = presentation.get("providers")
    if not isinstance(providers, list):
        raise ValueError("presentation.providers must include every selected provider")
    sources = {source["provider"]: source for source in result["sources"]}
    seen = set()
    for item in providers:
        if not isinstance(item, dict):
            raise ValueError("Provider presentation must be an object")
        provider = item.get("provider")
        if provider not in sources or provider in seen:
            raise ValueError("Presentation contains an unselected or duplicate provider")
        seen.add(provider)
        if not isinstance(item.get("conclusion"), str) or not item["conclusion"].strip() or len(item["conclusion"]) > 420:
            raise ValueError("Each provider needs a short conclusion")
        known = {row["id"] for row in sources[provider]["observations"]}
        refs = item.get("evidence_ids", [])
        if not isinstance(refs, list) or any(ref not in known for ref in refs) or known and not refs:
            raise ValueError("Provider conclusions must reference that provider's evidence")
        suggestions = item.get("suggestions", [])
        if (not isinstance(suggestions, list) or len(suggestions) > 2
                or any(not isinstance(text, str) or not text.strip() or len(text) > 180 for text in suggestions)):
            raise ValueError("Provider suggestions must contain at most two short actions (180 characters each)")
        if trend_hunt and suggestions:
            raise ValueError("Trend Hunt reports omit provider suggestions")
        selected = item.get("row_ids")
        if selected is not None and (not isinstance(selected, list) or not 1 <= len(selected) <= 6
                                     or len(set(selected)) != len(selected) or any(ref not in known for ref in selected)):
            raise ValueError("Select one to six distinct existing rows from the provider")
    if seen != set(sources):
        raise ValueError("Presentation must cover every selected provider")


COUNTER_LABELS = {
    "Saves": "saves_snapshot", "Likes": "likes_snapshot", "Views": "views_snapshot", "Comments": "comments_snapshot",
    "Comment count": "comments_snapshot", "Replies": "replies_snapshot", "Reposts": "reposts_snapshot",
    "Reactions": "reactions_snapshot", "Reddit score": "reddit_score", "Score": "reddit_score",
}


def display_metrics(row, labels):
    """Select interpretable values before estimates, independent of supplier field order."""
    def priority(metric):
        name = metric["name"]
        if name in {"app_list_price", "app_rating", "app_rating_count"}:
            return 0
        if name in {"trends_growth_percent", "trends_breakout_lower_bound"}:
            return 1
        return {"count": 0, "range_lower": 1, "range_upper": 1, "derived": 2,
                "index": 3, "estimate": 4}.get(metric["kind"], 5)

    readable = [m for m in row["measurements"] if metric_text(m, labels)]
    return sorted(readable, key=lambda m: (m["value"] is None, priority(m)))[:3]


def metric_text(metric, labels):
    value = metric["value"]
    name = metric["name"]
    if name in {"pinterest_wow", "pinterest_mom", "pinterest_yoy"} and value is not None:
        change = ">10,000%" if metric["kind"] == "range_lower" else f"{value:+g}%"
        return f"{labels[name]}: {change}"
    if name == "popularity" and metric["unit"] == "supplier_index":
        return None  # The supplier does not disclose the scale.
    if name in COUNTER_LABELS or name == "Trend rank":
        key = COUNTER_LABELS.get(name, "trend_rank")
        number = labels["unknown"] if value is None else f"{value:,}"
        return f"{labels[key]}: {number}"
    if name in {"app_list_price", "app_rating", "app_rating_count", "app_chart_position", "app_review_rating",
                "hn_points", "hn_comment_count", "trends_rss_traffic"}:
        if value is None:
            return labels[name] + ": " + labels["unknown"]
        if name == "app_list_price":
            return f"{labels[name]}: {value:g} {metric['unit']}"
        if name in {"app_rating", "app_review_rating"}:
            return f"{labels[name]}: {value:.2f}/5"
        suffix = "+" if name == "trends_rss_traffic" else ""
        return f"{labels[name]}: {value:,}{suffix}"
    if value is None:
        missing_names = {"comment_like_count": "likes_snapshot", "trends_top_index": "trends_index",
                         "trends_growth_percent": "trends_growth"}
        if metric["name"] in missing_names:
            return labels[missing_names[metric["name"]]] + ": " + labels["unknown"]
        return None
    if name == "share_of_messages" and metric["unit"] == "fraction":
        return f"{labels['share']}: {value * 100:.2f}%"
    names = {"searchVolume": labels["supplier_popularity"], "videoCount": labels["matched_videos"]}
    if metric["name"] == "trends_top_index":
        return f"{labels['trends_index']}: {value:g}/100"
    if metric["name"] == "trends_growth_percent":
        return f"{labels['trends_growth']}: +{value:g}%"
    if metric["name"] == "trends_breakout_lower_bound":
        return f"{labels['trends_breakout']}: >{value:g}%"
    if metric["name"] == "comment_like_count":
        return f"{labels['likes_snapshot']}: {value:,}"
    if name not in names and (metric["unit"] in {"percent", "fraction"} or metric["kind"] in {"index", "estimate", "derived"}):
        basis = metric.get("methodology")
        if not basis:
            return None
        if metric["unit"] == "fraction":
            return f"{name}: {value:.1%} ({compact(basis, 90)})"
        return f"{name}: {value:g} {metric['unit'].replace('_', ' ')} ({compact(basis, 90)})"
    name = names.get(metric["name"], metric["name"])
    number = f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
    unit = "" if metric["name"] in names else " " + metric["unit"].replace("_", " ")
    return f"{name}: {number}{unit}"


def youtube_comment_sample(rows):
    comments = [row for row in rows if row["signal_type"] == "comment"]
    videos = {video for row in comments for video in parse_qs(urlsplit(row["url"]).query).get("v", [])}
    return len(comments), len(videos)


def requested_period(run, labels):
    window, zone = run["requested_window"], ZoneInfo(run["timezone"])
    start, end = (datetime.fromisoformat(window[key].replace("Z", "+00:00")).astimezone(zone)
                  for key in ("start_at", "end_at"))
    if start.time() == end.time() == time.min:
        first, last = start.date(), end.date() - timedelta(days=1)
        dates = str(first) if first == last else f"{first} – {last}"
        return f"{dates} ({run['timezone']})"
    first, last = (value.isoformat(sep=" ", timespec="auto" if value.second or value.microsecond else "minutes")
                   for value in (start, end))
    return f"{first} – {last} ({run['timezone']}, {labels['end_exclusive']})"


def trend_collection_scope(run, source, labels):
    provider = source["provider"]
    requested = run.get("public_scope", {}).get(provider, run)
    topic = requested.get("topic")
    region = run.get("meta_region", requested.get("region")) if provider == "meta" else requested.get("region")
    effective = source.get("effective_filters", {})
    provenance = source.get("provenance", {})
    collection = provenance.get("collection") or {}
    target = {"app_store": run.get("app_store_app_id"), "hacker_news": run.get("hacker_news_thread"),
              "reddit": collection.get("linked_comment_id") or collection.get("comment_thread_id")
              if collection.get("scope") in {"known_thread", "known_comment"} else None}.get(provider)
    parts = [f"{labels['scope_target']}: {target}"] if target else [
        f"{labels['scope_topic']}: {topic}" if topic else labels["scope_broad"]]
    if provider == "chatgpt":
        parts.append(labels["scope_signals"])
    elif provider == "app_store" and not topic and not target:
        parts.append(labels["scope_top_free"])
    elif source.get("adapter") == "google_trends_rss":
        parts.append(labels["scope_rss"])
    scopes = collection.get("trends_scopes", []) if provider == "youtube" else provenance.get("scopes", [])
    inputs = [scope.get("seed") for scope in scopes if isinstance(scope, dict)] if isinstance(scopes, list) else []
    if provider == "tiktok":
        calls = collection.get("calls", [])
        if isinstance(calls, list):
            inputs.extend(call["arguments"].get("keyword") for call in calls
                          if isinstance(call, dict) and isinstance(call.get("arguments"), dict))
    if provider in {"reddit", "meta"}:
        terms = collection.get("search_terms")
        if isinstance(terms, list):
            inputs.extend(terms)
    receipts = [collection] + [route["provenance"].get("collection", {}) for route in provenance.get("routes", [])]
    inputs.extend(item.get("seed") for receipt in receipts for item in receipt.get("searched", []))
    communities = collection.get("communities")
    if provider == "reddit" and isinstance(communities, list):
        inputs.extend(f"r/{name.removeprefix('r/')}" for name in communities if isinstance(name, str) and name.strip())
    inputs = list(dict.fromkeys(value for value in inputs if isinstance(value, str) and value.strip()))
    if inputs:
        parts.append(f"{labels['scope_queries']}: " + ", ".join(inputs[:3]))
    markets = effective.get("regions")
    if not isinstance(markets, list):
        markets = [effective.get("region")]
    markets = [market for market in markets if isinstance(market, str) and market.strip()]
    if markets:
        parts.append(f"{labels['scope_region']}: " + ", ".join(markets))
    elif region:
        parts.append(f"{labels['scope_requested_region']}: {region}")
    if source.get("unsupported_filters"):
        parts.append(f"{labels['scope_unsupported']}: " + ", ".join(source["unsupported_filters"]))
    return compact(" · ".join(parts), 320)


def count_change(current, prior, labels):
    if prior == 0:
        return labels["new"] if current else ""
    return f"{labels['sample_change']}: {(current - prior) / prior:+.1%}"


def measurement_note(rows, labels):
    names = {m["name"] for row in rows for m in row["measurements"]}
    bases = [({"pinterest_wow", "pinterest_mom", "pinterest_yoy"}, "pinterest_basis"),
             ({"share_of_messages"}, "share_basis"), ({"trends_top_index"}, "index_basis"),
             ({"trends_growth_percent", "trends_breakout_lower_bound"}, "growth_basis"),
             ({"trends_rss_traffic"}, "rss_basis"), ({"searchVolume"}, "tok_basis"),
             ({"Reddit score", "Score"}, "score_basis"), ({"Trend rank", "app_chart_position"}, "rank_basis"),
             ({"app_rating"}, "app_basis")]
    return " ".join(labels[key] for metrics, key in bases if names & metrics)


def sample_text(source, shown, labels):
    """Count retained records, including context and comparison rows, before presentation filtering."""
    rows = source["observations"]
    if not rows:
        return labels["sample_unknown"] if source["status"] not in {"ok", "partial"} else f"0 {labels['items']}"
    provider = source["provider"]
    types = {"pin": "pins", "discussion": "threads" if provider in {"reddit", "hacker_news"} else "posts",
             "video": "videos", "comment": "comments", "ad_creative": "ads", "app_listing": "listings",
             "app_review": "reviews", "typed_search": "queries", "topic_group": "topics",
             "recommended_keyword": "suggestions_count", "sound": "sounds", "hashtag": "hashtags"}
    if provider == "chatgpt":
        counts = {"topics": len({r["title"] for r in rows}),
                  "sample_months": len({m["window"]["start_at"] for r in rows for m in r["measurements"]})}
    else:
        counts = Counter(types.get(r["signal_type"], "items") for r in rows)
    if provider == "meta":
        ads = source["provenance"].get("collection", {}).get("ads", {})
        pages = {ads.get(r["source_id"], {}).get("page_id") for r in rows} - {None}
        if pages:
            counts["pages"] = len(pages)
    parts = [f"{labels[key]}: {count:,}" for key, count in counts.items()]
    if shown < len(rows) and provider != "chatgpt":
        parts.append(f"{labels['shown']}: {shown}")
    counts = source.get("counts", {})
    routes = source.get("provenance", {}).get("routes", [])
    if routes and "unique_before_limit" in counts:
        for route in routes:
            adapter = route["adapter"] or ""
            label = ("Treg" if adapter.startswith("treg_") else "Monid" if adapter.startswith("monid_")
                     else "Pinterest Trends" if adapter == "pinterest_trends" else labels["native"])
            parts.append(f"{label}: {route['counts']['accepted']:,}")
        parts.extend((f"{labels['overlap']}: {counts['cross_route_duplicates']:,}",
                      f"{labels['unique']}: {counts['unique_before_limit']:,}",
                      f"{labels['retained']}: {len(rows):,}"))
    if source.get("counts", {}).get("limited"):
        parts.append(labels["limited"])
    return " · ".join(parts)


def build_report(result):
    analysis, run = result["analysis"], result["run"]
    trend_hunt = run.get("hunt_mode") == "trend_hunt"
    presentation = analysis.get("presentation", {})
    labels = {**LABELS, **presentation.get("labels", {})}
    supplied = {item["provider"]: item for item in presentation.get("providers", [])}
    requested = run["requested_window"]
    hypotheses = [] if trend_hunt else [item for item in analysis.get("hypotheses", [])
                                        if item.get("opportunity", {}).get("priority") != "defer"][:3]
    need_refs = {ref for item in hypotheses for ref in
                 item.get("opportunity", {}).get("demand_evidence_ids", item["evidence_ids"])}
    youtube_evidence = {}
    sources = result["sources"]
    title = "Niche Hunter · " + labels["trend_hunt"] if trend_hunt else "Niche Hunter"
    document = {"title": compact(presentation.get("title") or title, 100),
                "period": requested_period(run, labels),
                "theme": dict(THEME),
                "labels": labels, "providers": [],
                "overall": compact(analysis.get("summary", labels["pending"])) if len(sources) > 1 and not trend_hunt else "",
                "products": [], "attributions": []}
    for source in sources:
        provider = source["provider"]
        custom = supplied.get(provider, {})
        observations = source["observations"]
        by_id = {row["id"]: row for row in observations}
        if provider == "youtube":
            youtube_evidence = by_id
        if custom.get("row_ids"):
            selected = [by_id[value] for value in custom["row_ids"]]
        else:
            selected = observations
            if provider in {"app_store", "hacker_news", "linkedin", "x", "reddit"}:
                details = [row for row in selected if row["signal_type"] in {"app_review", "comment"}]
                if details:
                    summary = [row for row in selected if row["signal_type"] not in {"app_review", "comment"}]
                    selected = summary[:3] + details[:3]
            if provider == "youtube":
                detailed = [row for row in selected if row["signal_type"] != "video" or row.get("transcript_excerpts")]
                if detailed or not source.get("provenance", {}).get("mode") == "live_broker_collection":
                    selected = detailed
                conclusion_refs = set(custom.get("evidence_ids", []))
                primary_query = next((row["id"] for row in selected if row["signal_type"] == "typed_search"), None)
                selected = sorted(selected, key=lambda row: (
                    row["id"] != primary_query, row["id"] not in need_refs,
                    row["id"] not in conclusion_refs, row["signal_type"] != "typed_search"))
                excerpt_video = next((row for row in selected if row.get("transcript_excerpts")), None)
                if excerpt_video and excerpt_video not in selected[:6]:
                    selected = selected[:5] + [excerpt_video]
            if provider == "chatgpt" and source.get("actual_window"):
                start = source["actual_window"]["start_at"]
                selected = [row for row in selected if any(m["window"]["start_at"] == start for m in row["measurements"])]
            selected = selected[:6]
        rows = []
        storefronts = source.get("provenance", {}).get("storefronts", []) if provider == "app_store" else []
        live_reddit = provider == "reddit" and source.get("adapter") == "reddit_data_api"
        zone = ZoneInfo(run["timezone"]) if live_reddit else None
        history = source.get("provenance", {}).get("collection", {}).get("keyword_history", {})
        has_weeks = False
        for row in selected:
            displayed = display_metrics(row, labels)
            metrics = [metric_text(metric, labels) for metric in displayed]
            title = f"{row['source_id'].split(':', 1)[0]} · {row['title']}" if storefronts else row["title"]
            data = "; ".join(metrics) if metrics else compact(row["summary"], 160)
            if provider == "pinterest" and row["signal_type"] == "typed_search":
                series = history.get(row["source_id"], {}).get("weekly_index_by_end_date", {})
                start = datetime.fromisoformat(requested["start_at"].replace("Z", "+00:00")).astimezone(ZoneInfo(run["timezone"]))
                first_end = (start.date() + timedelta(days=6)).isoformat()
                points = [(day, value) for day, value in series.items() if day >= first_end]
                if points:
                    has_weeks = True
                    ends = points if len(points) == 1 else [points[0], points[-1]]
                    readings = " → ".join(f"{day} ({value:g}/100)" for day, value in ends)
                    data = f"{labels['weekly_index']}, {labels['week_end']} {readings} · {data}"
            if row["signal_type"] == "pin":
                when = row["published_at"][:10] if row["published_at"] else labels["undated"]
                data = when if data == title else f"{when} · {data}"
            if row["signal_type"] == "app_review":
                data = " · ".join((row["review_updated_at"][:10], data, compact(row["summary"], 160)))
            if row.get("transcript_excerpts"):
                displayed = []
                excerpt = row["transcript_excerpts"][0]
                minutes, seconds = divmod(excerpt["start_seconds"], 60)
                data = f"{minutes}:{seconds:02d} · {compact(excerpt['text'], 145)}"
            if provider in {"hacker_news", "x", "instagram", "linkedin"} and row["published_at"]:
                data = row["published_at"][:10] + " · " + data
            if live_reddit and row["published_at"]:
                published = datetime.fromisoformat(row["published_at"].replace("Z", "+00:00")).astimezone(zone)
                data = published.date().isoformat() + " · " + data
            rows.append({"id": row["id"], "signal": compact(title, 110), "url": row["url"],
                         "data": data, "measurements": displayed})
        actual = source.get("actual_window")
        coverage = ""
        if actual and actual != requested:
            if actual.get("start_at") and actual.get("end_at"):
                coverage = actual["start_at"][:10] + " / " + actual["end_at"][:10] + " (" + labels["end_exclusive"] + ")"
            else:
                coverage = labels["unknown"] + " (" + actual.get("semantics", "unknown") + ")"
        elif not actual:
            coverage = labels["unknown"]
        collection = source.get("provenance", {}).get("collection", {})
        if (provider == "instagram" and actual and actual["semantics"] == "rolling"
                and isinstance(collection.get("hashtag"), str) and actual.get("start_at") and actual.get("end_at")):
            coverage = f"#{collection['hashtag']} · {actual['start_at'][:16].replace('T', ' ')} / {actual['end_at'][:16].replace('T', ' ')} UTC"
        if provider == "x" and collection.get("uses_authorized_api_credits"):
            coverage = ". ".join(filter(None, (coverage, labels["x_api_credits"])))
        if storefronts:
            scopes = [scope["region"] if scope["status"] == "partial"
                      else f"{scope['region']} ({scope['status']})" for scope in storefronts]
            coverage = " · ".join([labels["current_snapshot"] if actual else labels["unknown"], *scopes])
        elif provider in {"app_store", "google_trends"} and actual:
            region = source["effective_filters"].get("region")
            if actual["semantics"] == "snapshot":
                coverage = f"{labels['current_snapshot']} · {region} · {source['provenance']['retrieved_at']}"
            elif source["effective_filters"].get("topic"):
                scope = f"{labels['trends_seed']}: {source['effective_filters']['topic']}"
                coverage = ". ".join(filter(None, (coverage, scope, region)))
        review_samples = source.get("provenance", {}).get("review_samples", {})
        if provider == "app_store" and review_samples:
            retained = sum(row["signal_type"] == "app_review" for row in observations)
            details = [coverage, f"{labels['app_review_sample']}: {retained}"]
            if any(not sample["reached_start"] for sample in review_samples.values()):
                details.append(labels["app_review_depth"])
            if any(sample["status"] != "sampled" for sample in review_samples.values()):
                details.append(labels["app_review_unavailable"])
            coverage = ". ".join(filter(None, details))
        if provider == "youtube" and observations:
            scopes = source.get("provenance", {}).get("collection", {}).get("trends_scopes", [])
            ranges = list(dict.fromkeys(scope["actual_window"]["start_at"][:10] + " / "
                + scope["actual_window"]["end_at"][:10] for scope in scopes if scope["actual_window"] != requested))
            if ranges:
                coverage = "Trends: " + "; ".join(ranges[:2]) + " (" + labels["end_exclusive"] + "); " + labels["comments_window"]
            seeds = list(dict.fromkeys(scope["seed"] for scope in scopes if scope.get("seed")))
            comments, videos = youtube_comment_sample(observations)
            details = [coverage] if coverage else []
            if seeds:
                details.append(labels["trends_seed"] + ": " + ", ".join(seeds))
            if comments:
                details += [f"{labels['retained_comments']}: {comments}", f"{labels['comment_videos']}: {videos}"]
            else:
                details.append(labels["no_comments"])
            coverage = ". ".join(details)
        if provider == "meta":
            collection = source.get("provenance", {}).get("collection", {})
            counts = collection.get("new_ads_in_sample")
            if isinstance(counts, dict) and all(type(counts.get(key)) is int for key in ("current", "baseline")):
                detail = f"{counts['current']} current-period starts in the sample"
                if collection.get("comparison_requested"):
                    detail += f"; {counts['baseline']} baseline starts in the sample"
                    if not collection.get("comparable_periods"):
                        detail += "; incomplete comparison"
                    elif change := count_change(counts["current"], counts["baseline"], labels):
                        detail += " · " + change
                coverage = ". ".join(filter(None, (coverage, detail)))
        if live_reddit:
            collection = source["provenance"]["collection"]
            counts = collection.get("new_posts_in_sample")
            if isinstance(counts, dict) and all(type(counts.get(key)) is int for key in ("current", "baseline")):
                details = [coverage, f"{labels['reddit_sample_posts']}: {counts['current']}"]
                if trend_hunt and collection.get("comparison_requested"):
                    details.append(f"{labels['reddit_prior_posts']}: {counts['baseline']}")
                    if collection.get("listing_reached_window_start") and not source["counts"].get("limited"):
                        details.append(count_change(counts["current"], counts["baseline"], labels))
                if not collection.get("listing_reached_window_start"):
                    details.append(labels["reddit_sample_depth"])
                comments = sum(row["signal_type"] == "comment" for row in observations)
                if not comments:
                    details.append(labels["reddit_no_comments"])
                receipts = collection.get("comment_threads")
                threads = sum(item["retained"] > 0 for item in receipts
                              if isinstance(item, dict) and type(item.get("retained")) is int) if isinstance(receipts, list) else 0
                if threads > 1:
                    details.append(f"{labels['reddit_threads_sampled']}: {threads}")
                coverage = ". ".join(filter(None, details))
        broker_routes = [route for route in source.get("provenance", {}).get("routes", [source])
                         if route["provenance"].get("mode") == "live_broker_collection"]
        if broker_routes:
            if provider == "pinterest":
                coverage = ""
            scope_notes = []
            for route in broker_routes:
                supplier = ("Pinterest Trends" if route["adapter"] == "pinterest_trends" else
                            "Monid" if route["adapter"].startswith("monid_") else "Treg")
                if route["adapter"] == "pinterest_trends" and route["effective_filters"].get("region"):
                    supplier += " " + route["effective_filters"]["region"]
                route_window = route.get("actual_window")
                if route_window and route_window.get("start_at"):
                    start, end = route_window["start_at"][:10], route_window["end_at"][:10]
                    period = start if start == end else f"{start} / {end}"
                    if route_window["semantics"] == "calendar":
                        period += f" ({labels['end_exclusive']})"
                else:
                    period = labels["current_snapshot"] if route_window else labels["unknown"]
                label = supplier + " · " + period
                if route["status"] not in {"ok", "partial"}:
                    label = supplier + " · " + route["status"].replace("_", " ")
                if route["usage"].get("monid_charge_unknown"):
                    label += " · $" + labels["unknown"]
                elif route["usage"].get("monid_wallet_micro_usd"):
                    label += f" · ${route['usage']['monid_wallet_micro_usd'] / 1_000_000:.6f}".rstrip("0")
                if route["usage"].get("treg_charge_unknown"):
                    label += " · $" + labels["unknown"]
                elif route["usage"].get("treg_wallet_micro_usd"):
                    label += f" · ${route['usage']['treg_wallet_micro_usd'] / 1_000_000:.6f}".rstrip("0")
                scope_notes.append(label)
            coverage = " · ".join(filter(None, [coverage, *scope_notes]))
        sample = sample_text(source, len(rows), labels)
        coverage = " · ".join(filter(None, (coverage, f"{labels['sample']} — {sample}")))
        conclusion = custom.get("conclusion")
        if not conclusion and len(sources) == 1 and observations and not trend_hunt:
            conclusion = analysis.get("summary")
        if not conclusion:
            known = set(by_id)
            findings = [item["text"] for item in analysis.get("findings", [])
                        if known.intersection(item["evidence_ids"])]
            conclusion = " ".join(findings[:2]) or source["reason"]
            if (trend_hunt or len(sources) == 1) and analysis.get("status") == "pending":
                conclusion = f"{labels['pending']} {conclusion}"
        section = {"provider": provider, "name": NAMES.get(provider, provider), "rows": rows,
                   "coverage": coverage, "conclusion": compact(conclusion), "status": source["status"],
                   "suggestions": [] if trend_hunt else [compact(text, 180) for text in custom.get("suggestions", [])],
                   "note": labels["ads_basis"] if provider == "meta" and rows else measurement_note(rows, labels),
                   "chart": None}
        if any(row["signal_type"] == "pin" for row in observations):
            section["note"] = " ".join(filter(None, (section["note"], labels["pins_basis"])))
        if has_weeks:
            section["note"] += " " + labels["weekly_basis"]
        if trend_hunt:
            section["collection_scope"] = trend_collection_scope(run, source, labels)
        if provider == "chatgpt" and rows:
            section["delta_column"] = labels["month_change"]
            changes = {}
            for comparison in source.get("comparisons", []):
                refs = comparison.get("evidence_ids", [])
                delta = comparison.get("percentage_point_change")
                if (comparison.get("method") == "adjacent_calendar_month_share_change" and len(refs) == 2
                        and all(ref in by_id for ref in refs) and type(delta) in (int, float) and math.isfinite(delta)):
                    changes[refs[0]] = (round(delta, 2), comparison.get("baseline"))
            candidates = []
            for row in rows:
                delta, prior = changes.get(row["id"], (None, None))
                if delta is None:
                    row["delta"] = labels["unknown"]
                    continue
                if prior is not None:
                    row["data"] = f"{labels['prior']}: {prior:.2%} · " + row["data"]
                row["delta"] = f"{delta:+g}" if delta else "0"
                candidates.append({"label": row["signal"], "value": delta, "display": row["delta"],
                                   "formatted_value": row["delta"], "evidence_id": row["id"]})
            if len(candidates) >= 2 and any(item["value"] for item in candidates):
                section["chart"] = candidates
        elif provider != "app_store" and source.get("adapter") != "google_trends_rss":
            # Compare compatible observations only, using their original units and windows.
            candidates, signatures = [], set()
            for row in rows:
                metrics = row["measurements"]
                if not metrics or metrics[0]["value"] is None:
                    break
                metric = metrics[0]
                value = metric["value"]
                if value < 0 or (metric["kind"] != "count" and metric["name"] != "trends_top_index"):
                    break
                if metric["name"] in {"Trend rank", "Score", "Reddit score"} or metric["unit"] in {"rank", "position"}:
                    break
                if metric["name"] == "trends_top_index" and (not metric.get("comparison_group") or value > 100):
                    break
                signatures.add((metric["name"], metric["unit"], str(sorted(metric["window"].items())),
                                metric.get("comparison_group")))
                display = metric_text(metric, labels)
                candidates.append({"label": row["signal"], "value": value, "display": display,
                                   "formatted_value": display.split(": ", 1)[-1], "evidence_id": row["id"]})
            if len(candidates) == len(rows) and len(rows) >= 2 and len(signatures) == 1 and any(item["value"] > 0 for item in candidates):
                section["chart"] = candidates
                section["chart_caption"] = candidates[0]["display"].split(": ", 1)[0]
                if metric["name"] == "trends_top_index":
                    section["scale_max"] = 100
        document["providers"].append(section)
        if source.get("provenance", {}).get("license"):
            document["attributions"].append("OpenAI Signals, CC BY 4.0. Derived presentation by Niche Hunter.")
        if provider == "youtube" and observations:
            document["attributions"].append("Data sources: Google Trends (YouTube Search) and YouTube. Relative interest is not a search count; likes are current snapshots.")
    # The calling agent orders its best ideas. The short report displays at most three.
    for hypothesis in hypotheses:
        opportunity = hypothesis.get("opportunity", {})
        description = hypothesis.get("brief") or hypothesis["value_proposition"] + ". " + hypothesis["product_format"]
        cited = dict.fromkeys(opportunity.get("demand_evidence_ids", hypothesis["evidence_ids"]))
        comments, videos = youtube_comment_sample(youtube_evidence[ref] for ref in cited if ref in youtube_evidence)
        document["products"].append({"title": compact(hypothesis["title"], 100),
            "channel": compact(hypothesis["channel"], 100), "need": compact(hypothesis["problem"], 180),
            "description": compact(description, 400), "untested": opportunity.get("channel_fit") == "untested",
            "action": labels["research_first"] if opportunity.get("priority") == "research_more" else "",
            "evidence": f"{labels['cited_comments']}: {comments}. {labels['cited_videos']}: {videos}." if comments else ""})
    return document


def escape_md(value):
    return re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", str(value)).replace("\n", " ")


def chart_lines(section):
    delta_column = section.get("delta_column")
    maximum = section.get("scale_max") or max(abs(item["value"]) for item in section["chart"])
    lines = [delta_column or section["chart_caption"]]
    for item in section["chart"]:
        value = item["value"]
        if delta_column:
            bar = "#" * round(abs(value) / maximum * 9)
            left, right = (bar, "") if value < 0 else ("", bar)
            bars = f"{left:>9}|{right:<9}"
        else:
            bars = ("#" * round(value / maximum * 18)).ljust(18)
        lines.append(f"{compact(item['label'], 30):<30} {bars} {item['display']}")
    return lines


def markdown_report(document):
    labels = document["labels"]
    lines = ["# " + escape_md(document["title"]), "", labels["requested"] + ": " + document["period"], ""]
    for section in document["providers"]:
        lines += ["## " + section["name"], ""]
        if section.get("collection_scope"):
            lines += [labels["collection_scope"] + ": " + escape_md(section["collection_scope"]), ""]
        if section["coverage"]:
            lines += [labels["coverage"] + ": " + section["coverage"], ""]
        headers = [labels["signal"], labels["data"]]
        if section.get("delta_column"):
            headers.append(section["delta_column"])
        lines += ["| " + " | ".join(escape_md(value) for value in headers) + " |",
                  "| " + " | ".join(["---"] * len(headers)) + " |"]
        if section["rows"]:
            for row in section["rows"]:
                cells = [f"[{escape_md(row['signal'])}]({row['url']})", escape_md(row["data"])]
                if section.get("delta_column"):
                    cells.append(escape_md(row["delta"]))
                lines.append("| " + " | ".join(cells) + " |")
        else:
            lines.append(f"| - | {escape_md(section['status'])} |")
        if section["note"]:
            lines += ["", escape_md(section["note"])]
        if section["chart"]:
            lines += ["", "```text", *chart_lines(section), "```"]
        lines += ["", escape_md(section["conclusion"]), ""]
        if section["suggestions"]:
            lines += ["**" + escape_md(labels["suggestions"]) + "**", "",
                      *["- " + escape_md(text) for text in section["suggestions"]], ""]
    if document["overall"]:
        lines += ["## " + labels["overall"], "", escape_md(document["overall"]), ""]
    if document["products"]:
        lines += [("### " if document["overall"] else "## ") + labels["ideas"], ""]
        for index, item in enumerate(document["products"], 1):
            route = item["channel"] + (" (" + labels["proposed"] + ")" if item["untested"] else "")
            action = escape_md(item["action"]) + ". " if item.get("action") else ""
            description = " ".join(filter(None, (item["description"], item.get("evidence"))))
            lines += [f"{index}. **{action}{escape_md(route)} -> {escape_md(item['need'])} -> {escape_md(item['title'])}.** "
                      + escape_md(description), ""]
    for attribution in document["attributions"]:
        lines += [attribution, ""]
    return "\n".join(lines)


def text_row(cells, widths):
    wrapped = [textwrap.wrap(value, width) or [""] for value, width in zip(cells, widths)]
    return ["| " + " | ".join(f"{value:<{width}}" for value, width in zip(line, widths)) + " |"
            for line in zip_longest(*wrapped, fillvalue="")]


def text_report(document, width=96):
    labels = document["labels"]
    lines = [document["title"], "=" * min(width, len(document["title"])), labels["requested"] + ": " + document["period"], ""]
    for section in document["providers"]:
        lines += [section["name"], "-" * len(section["name"])]
        if section.get("collection_scope"):
            lines += textwrap.wrap(labels["collection_scope"] + ": " + section["collection_scope"], width)
        if section["coverage"]:
            lines += [labels["coverage"] + ": " + section["coverage"]]
        headers = [labels["signal"], labels["data"]]
        widths = [34, width - 41]
        if section.get("delta_column"):
            headers.append(section["delta_column"])
            usable = width - 10
            left, delta = min(34, usable * 4 // 10), min(28, usable * 3 // 10)
            widths = [left, usable - left - delta, delta]
        lines += text_row(headers, widths)
        lines.append("+" + "+".join("-" * (column + 2) for column in widths) + "+")
        rows = section["rows"] or [{"signal": "-", "data": section["status"]}]
        for row in rows:
            cells = [row["signal"], row["data"]]
            if section.get("delta_column"):
                cells.append(row["delta"])
            lines += text_row(cells, widths)
        lines += [""]
        if section["note"]:
            lines += textwrap.wrap(section["note"], width) + [""]
        if section["chart"]:
            lines += [*chart_lines(section), ""]
        lines += textwrap.wrap(section["conclusion"], width) + [""]
        if section["suggestions"]:
            lines.append(labels["suggestions"] + ":")
            for text in section["suggestions"]:
                lines += textwrap.wrap(text, width, initial_indent="- ", subsequent_indent="  ")
            lines.append("")
    if document["overall"]:
        lines += [labels["overall"], "-" * len(labels["overall"])] + textwrap.wrap(document["overall"], width) + [""]
    if document["products"]:
        lines += [labels["ideas"] + ":"] if document["overall"] else [labels["ideas"], "-" * len(labels["ideas"])]
        for index, item in enumerate(document["products"], 1):
            proposed = " (" + labels["proposed"] + ")" if item["untested"] else ""
            action = item["action"] + ". " if item.get("action") else ""
            description = " ".join(filter(None, (item["description"], item.get("evidence"))))
            route = f"{index}. {action}{item['channel']}{proposed} -> {item['need']} -> {item['title']}."
            lines += textwrap.wrap(f"{route} {description}", width) + [""]
    for attribution in document["attributions"]:
        lines += textwrap.wrap(attribution, width) + [""]
    return "\n".join(lines)
