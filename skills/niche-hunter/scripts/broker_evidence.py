"""Plan and normalize Monid and Treg evidence using the shared research contract."""

import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from itertools import zip_longest
from urllib.parse import parse_qs, urlencode, urlsplit

import brokers
import pinterest
import research
from youtube_trends import normalize_scopes, query_url, trends_window

SNAPSHOT = {"start_at": None, "end_at": None, "timezone": "UTC", "semantics": "snapshot"}
PERIODS = {"today": 1, "this-day": 1, "last-day": 1, "this-week": 7, "last-week": 7,
           "this-month": 30, "last-month": 30, "last-year": 365, "all-time": float("inf"),
           "all": float("inf"), "any": float("inf")}


def local_settings(selected, without_monid=False):
    wanted = set()
    if "pinterest" in selected:
        wanted.add("pinterest")
    if not without_monid and set(selected) & (brokers.MONID_ROUTES.keys() | {"pinterest"}):
        wanted.add("monid")
    if set(selected) & brokers.TREG_ROUTES.keys():
        wanted.add("treg")
    return brokers.settings(wanted)


def plan(config, providers, *, budget=brokers.DEFAULT_TREG_BUDGET, monid_calls=brokers.DEFAULT_MONID_CALLS,
         without_monid=False, topic=None, region=None, meta_region=None, reddit_thread=None,
         social_targets=None, treg_providers=None, maximum=100, pinterest_calls=pinterest.DEFAULT_CALLS,
         pinterest_search_calls=pinterest.DEFAULT_CALLS,
         monid_pinterest_cents=brokers.DEFAULT_MONID_PINTEREST_CENTS):
    research.require(treg_providers is None or set(treg_providers) <= set(providers) & brokers.TREG_ROUTES.keys(),
                     "Use only selected, supported platforms in the Treg provider filter.")
    routes = {}
    monid_routes, treg_routes = [], []
    remaining = budget
    for provider in providers:
        row = {}
        if provider == "pinterest":
            research.require(type(pinterest_search_calls) is int and pinterest_search_calls >= 0,
                             "Use a nonnegative Pinterest search limit.")
            row["pinterest"] = pinterest.trends_plan(
                brokers.readiness(config, "pinterest", provider), region, min(pinterest_calls, maximum), topic)
            research.require(type(monid_pinterest_cents) is int and monid_pinterest_cents >= 0,
                             "Use whole nonnegative US cents for Monid Pinterest.")
            if not without_monid:
                info = brokers.readiness(config, "monid", provider)
                cap = monid_pinterest_cents * brokers.MICRO_USD_PER_CENT
                pages = min(pinterest_search_calls, maximum, cap // brokers.MONID_PIN_CEILING)
                if not info["ready"] or not monid_calls:
                    pages = 0
                row["monid"] = {**info, "ready": pages > 0, "paid": True, "planned_data_calls": pages,
                                "planned_attempts": 1 + pages * (1 + brokers.MONID_POLL_ATTEMPTS) if pages else 0,
                                "status": "ready" if pages else "configure_or_confirm_use" if not info["ready"] else "budget_required",
                                "estimated_limit_micro_usd": cap if pages else 0}
        if provider in brokers.MONID_ROUTES and not without_monid and not (provider == "reddit" and reddit_thread):
            info = brokers.readiness(config, "monid", provider)
            row["monid"] = {**info, "status": "configure_or_confirm_use",
                            "planned_attempts": 0, "planned_data_calls": 0}
            if info["ready"]:
                monid_routes.append(row["monid"])
        if (provider in brokers.TREG_ROUTES and not (social_targets or {}).get(provider)
                and (treg_providers is None or provider in treg_providers)):
            route = {("tiktok", True): "suggest", ("x", False): "x_trending"}.get(
                (provider, bool(topic)), brokers.TREG_ROUTES[provider])
            info = brokers.readiness(config, "treg", provider)
            needs_topic = provider in {"instagram", "linkedin", "meta", "google_trends"} and not topic
            selected_region = meta_region or region
            needs_country = provider == "meta" and not re.fullmatch(r"[A-Z]{2}", (selected_region or "").strip().upper())
            ceiling = brokers.TREG_ENDPOINTS[route][2]
            status = "ready"
            if provider == "pinterest" and not pinterest_search_calls:
                status = "limit_exhausted"
            elif needs_topic or needs_country:
                status = "use_topic_and_country" if needs_country else "use_topic"
            elif not info["ready"]:
                status = "configure_or_confirm_use"
            elif remaining < ceiling:
                status = "budget_required"
            ready = status == "ready"
            row["treg"] = {**info, "ready": ready, "status": status, "endpoint": route,
                           "planned_attempts": int(ready), "call_ceiling_usd": brokers.usd(ceiling)}
            if ready:
                remaining -= ceiling
                if route in brokers.TREG_PAGINATED:
                    treg_routes.append((row["treg"], ceiling))
        if row:
            routes[provider] = row
    if monid_routes:
        share, extra = divmod(monid_calls, len(monid_routes))
        for index, route in enumerate(monid_routes):
            calls = share + (index < extra)
            route.update(ready=calls > 0, status="ready" if calls else "limit_exhausted", planned_data_calls=calls,
                         planned_attempts=calls * (1 + brokers.MONID_POLL_ATTEMPTS) + brokers.MONID_SCHEMA_CHECKS
                         if calls else 0)
    if treg_routes:
        share = remaining // len(treg_routes)
        for route, ceiling in treg_routes:
            route["planned_attempts"] = 1 + min(maximum - 1, share // ceiling)
            if route["endpoint"] == "pinterest":
                route["planned_attempts"] = min(route["planned_attempts"], pinterest_search_calls)
    return routes


def plan_summary(plan, budget, monid_calls):
    paid = plan.get("pinterest", {}).get("monid", {})
    return {"monid_pinterest_budget_usd": brokers.usd(paid.get("estimated_limit_micro_usd", 0)),
            "planned_monid_pin_searches": paid.get("planned_data_calls", 0),
            "treg_budget_usd": brokers.usd(budget), "monid_calls_per_run": monid_calls,
            "planned_pinterest_api_calls": plan.get("pinterest", {}).get("pinterest", {}).get("planned_attempts", 0),
            "planned_monid_data_calls": sum(routes.get("monid", {}).get("planned_data_calls", 0) for routes in plan.values()),
            "planned_treg_calls": sum(routes.get("treg", {}).get("planned_attempts", 0) for routes in plan.values()),
            "maximum_attempts": sum(route["planned_attempts"] for routes in plan.values() for route in routes.values())}


def usage_summary(net, limits):
    receipts = net.calls
    charge = sum(call.get("charged_micro_usd") or 0 for call in receipts if call["broker"] == "treg")
    pins = [call for call in receipts if call.get("endpoint") == brokers.MONID_PINTEREST["endpoint"]]
    return {**limits, "monid_attempts": sum(call["broker"] == "monid" for call in receipts),
            "pinterest_api_calls": sum(call["broker"] == "pinterest" for call in receipts),
            "monid_data_calls": sum(call["broker"] == "monid" and call["operation"] == "/v1/run" for call in receipts),
            "treg_attempts": sum(call["broker"] == "treg" for call in receipts),
            "reported_monid_charge_usd": brokers.usd(sum(call["charged_micro_usd"] or 0 for call in pins)),
            "monid_charge_unknown": any(call["charged_micro_usd"] is None for call in pins),
            "known_treg_wallet_charge_usd": brokers.usd(charge),
            "treg_charge_unknown": any(call["broker"] == "treg" and call["charged_micro_usd"] is None for call in receipts)}


def text(value):
    return " ".join(value.split())[:1000] if isinstance(value, str) else ""


def field(row, *names):
    for name in names:
        if row.get(name) is not None:
            return row[name]
    return None


def period_at(value, retrieved):
    try:
        if type(value) in (int, float) or (isinstance(value, str) and value.isdigit()):
            number = float(value)
            result = datetime.fromtimestamp(number / 1000 if number > 10**11 else number, research.UTC)
        elif isinstance(value, str):
            try:
                result = research.timestamp(value)
            except ValueError:
                result = parsedate_to_datetime(value)
        else:
            return None
        if result.tzinfo is not None and result <= research.timestamp(retrieved):
            return research.iso(result)
    except (ValueError, OverflowError, TypeError, OSError):
        pass
    return None


def in_window(value, period):
    return value is not None and research.timestamp(period["start_at"]) <= research.timestamp(value) < research.timestamp(period["end_at"])


def count_measurements(row, specs):
    out = []
    for label, names in specs.items():
        value = field(row, *names)
        if isinstance(value, str) and re.fullmatch(r"\d{1,15}", value):
            value = int(value)
        if type(value) is int and value >= 0:
            out.append({"name": label, "kind": "count", "unit": "count", "value": value, "window": dict(SNAPSHOT),
                        "methodology": "Supplier-reported counter at retrieval."})
    return out


def evidence(source_id, url, title, summary, signal, run, retrieved, published=None, measures=(), limits=()):
    return {"source_id": source_id, "url": url, "title": title[:300], "summary": summary[:1000],
            "signal_type": signal, "topic_terms": [run["topic"]] if run["topic"] else [],
            "quality": "provider_claim_unverified" if signal in {"typed_search", "recommended_keyword", "topic_group"}
            else "proxy_content_signal", "published_at": published, "retrieved_at": retrieved,
            "metric_observed_at": retrieved if measures else None, "limitations": list(limits),
            "measurements": list(measures)}


def rows_at(payload, *paths):
    for path in paths:
        value = payload
        for key in path.split(".") if path else ():
            value = value.get(key) if isinstance(value, dict) else None
        if isinstance(value, list):
            return value
    if payload is None:
        return []
    raise ValueError("Unrecognized result list")


def monid_inputs(schema, required_fields, optional_fields):
    research.require(isinstance(schema, dict) and isinstance(schema.get("properties"), dict),
                     "Monid input schema unavailable")
    properties = schema["properties"]
    result = {}
    for names, value in required_fields + optional_fields:
        key = next((name for name in names if name in properties), None)
        if key is not None:
            choices = properties[key].get("enum", []) if isinstance(properties[key], dict) else []
            if value is not None and (not choices or value in choices):
                result[key] = value
        if (names, value) in required_fields:
            research.require(key in result, "Monid target field unrecognized")
    research.require(all(key in result for key in schema.get("required", [])), "Monid requires unsupported arguments")
    return result


def monid_window(schema, run, now):
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    for key in ("postedWithin", "timeRange", "time", "period"):
        if not isinstance(properties.get(key), dict):
            continue
        choices = properties[key].get("enum", [])
        age = (now - research.timestamp(run["requested_window"]["start_at"])).total_seconds() / 86400
        use = min((value for value in choices if PERIODS.get(value, 0) >= age), key=PERIODS.get, default=None)
        if not choices and key == "postedWithin" and age <= 7:
            use = "this-week"
        if use:
            return ((key,), use)
    return (("postedWithin",), None)


def social_id(value, pattern):
    value = str(value or "")
    return value if re.fullmatch(pattern, value) else None


def monid_row(provider, row, run, retrieved, parent=None):
    if not isinstance(row, dict):
        return None
    published = period_at(field(row, "publishedAt", "createdAt", "postedAt", "createTime", "create_time",
                                "published_at", "posted_at", "created_utc", "createdUtc", "timestamp", "publishDate"), retrieved)
    youtube_context = provider == "youtube" and parent is None
    if not youtube_context and not in_window(published, run["requested_window"]):
        return None
    summary = text(field(row, "text", "body", "selftext", "caption", "description", "desc", "content", "commentText"))
    title = text(row.get("title")) or summary
    url = field(row, "url", "permalink", "videoUrl", "webUrl", "webVideoUrl", "link")
    link = urlsplit(url) if isinstance(url, str) else urlsplit("")
    identifier = field(row, "id", "videoId", "postId", "commentId", "aweme_id", "cid", "name", "comment_id", "video_id", "post_id")
    signal = "comment" if parent else "discussion" if provider == "reddit" else "video"
    if provider == "tiktok":
        match = re.fullmatch(r"/(@[A-Za-z0-9._]+/video/[0-9]{5,25})/?", link.path)
        if parent:
            cid = social_id(identifier, r"[0-9]{5,25}")
            if not cid:
                return None
            identifier, url = f"comment:{parent['source_id']}:{cid}", parent["url"]
        elif match and link.hostname in {"www.tiktok.com", "tiktok.com"}:
            identifier, url = match[1].split("/")[-1], "https://www.tiktok.com/" + match[1]
        else:
            identifier = social_id(identifier, r"[0-9]{5,25}")
            creator = row.get("author")
            creator = field(creator, "handle", "uniqueId", "username") if isinstance(creator, dict) else creator
            handle = social_id(creator or field(row, "username", "authorHandle"), r"@?[A-Za-z0-9._]{1,40}")
            if not (identifier and handle):
                return None
            url = f"https://www.tiktok.com/@{handle.lstrip('@')}/video/{identifier}"
    elif provider == "youtube":
        if parent:
            cid = social_id(identifier, r"[A-Za-z0-9_.-]{1,200}")
            if not cid:
                return None
            identifier, url = "comment:" + cid, f"{parent['url']}&lc={cid}"
        else:
            if not identifier and link.hostname in {"youtube.com", "www.youtube.com", "youtu.be"}:
                identifier = parse_qs(link.query).get("v", [link.path.strip("/").split("/")[-1]])[0]
            identifier = social_id(identifier, r"[A-Za-z0-9_-]{11}")
            if not identifier:
                return None
            identifier, url = "video:" + identifier, "https://www.youtube.com/watch?v=" + identifier
    elif parent:
        cid = social_id(str(identifier or "").removeprefix("t1_"), r"[a-z0-9]{1,16}")
        if not cid:
            return None
        identifier, url = "t1_" + cid, parent["url"].rstrip("/") + f"/{cid}/"
    else:
        if link.hostname not in {None, "reddit.com", "www.reddit.com", "old.reddit.com"}:
            return None
        match = re.fullmatch(r"/r/[A-Za-z0-9_]+/comments/([a-z0-9]{1,16})(?:/[^/]+)?/?", link.path)
        if not match:
            # The documented search can return a post URL or a fullname and subreddit.
            pid = social_id(str(identifier or "").removeprefix("t3_"), r"[a-z0-9]{1,16}")
            name = social_id(str(field(row, "subreddit", "community", "subredditName") or "").removeprefix("r/"), r"[A-Za-z0-9_]{2,21}")
            if not pid or not name:
                return None
            url = f"https://www.reddit.com/r/{name}/comments/{pid}/_/"
        else:
            pid, url = match[1], "https://www.reddit.com" + link.path.rstrip("/") + ("/_/" if link.path.rstrip("/").endswith("/" + match[1]) else "/")
        identifier = "t3_" + pid
    if not title:
        return None
    stats = row.get("stats")
    measures = count_measurements({**(stats if isinstance(stats, dict) else {}), **row}, {
        "Likes": ("likes", "likeCount", "like_count", "diggCount", "digg_count"),
        "Views": ("views", "viewCount", "view_count", "playCount", "play_count"),
        "Comments": ("commentCount", "comment_count", "num_comments", "numComments"),
        "Score": ("score", "upvotes"),
    })
    limits = ("Video discovery context. Comment timing is checked separately.",) if youtube_context else ()
    return evidence(identifier, url, title, summary or title, signal, run, retrieved, measures=measures,
                    published=published, limits=limits)


def sample_order(posts, comments):
    # Keep representation from different threads or videos before filling from one large page.
    return posts[:3] + [comment for batch in zip_longest(*comments) for comment in batch if comment] + posts[3:]


def collect_monid(net, provider, run, maximum, call_limit, community=None):
    import reddit

    data_calls = 0

    def call(operation, action, inputs=None):
        nonlocal data_calls
        if operation == "run":
            research.require(data_calls < call_limit, "Monid data-call plan is exhausted.")
            data_calls += 1
        return net.monid_call(operation, provider, action, inputs, attempts_left=1 + brokers.MONID_POLL_ATTEMPTS)

    action = "subreddit-posts" if provider == "reddit" and (community or not run["topic"]) else "search"
    seed_count = max(1, call_limit // 3)
    seeds = [run["topic"]] if run["topic"] else [row[provider][0] for row in research.CATALOG["categories"][:seed_count]]
    if action == "subreddit-posts" and community:
        seeds = [reddit.scope(run["topic"], community)]
    schema, status = call("inspect", action)
    if status != "ok" or not isinstance(schema, dict):
        return [], status if status != "ok" else "unavailable", [], {}
    page_paths = ("", "items", "results", "posts", "videos", "data", "data.items", "data.posts", "data.videos", "data.results")
    posts, comments, tried, observed, statuses = [], [], [], set(), []
    for seed in seeds:
        if "monid" in net.blocked:
            break
        names = ("subreddit", "community", "subredditName", "name") if action == "subreddit-posts" else ("query", "keyword", "q", "searchQuery")
        params = monid_inputs(schema, [(names, seed)], [(("limit", "maxResults", "count"), min(10 if provider == "reddit" else 20, maximum)),
                    monid_window(schema, run, net.clock())])
        tried.append({"seed": seed, "input": params})
        payload, state = call("run", action, params)
        statuses.append(state)
        if state != "ok":
            continue
        retrieved = research.iso(net.clock())
        page = rows_at(payload, *page_paths)
        for item in page[:20]:
            row = monid_row(provider, item, run, retrieved)
            if row and row["source_id"] not in observed:
                if (community and provider == "reddit" and run["topic"]
                        and run["topic"].casefold() not in (row["title"] + " " + row["summary"]).casefold()):
                    continue
                posts.append(row)
                observed.add(row["source_id"])
    if posts and maximum > 1 and data_calls < call_limit and "monid" not in net.blocked:
        schema, status = call("inspect", "comments")
        statuses.append(status)
        if status == "ok" and isinstance(schema, dict):
            for parent in posts[:min(maximum - 1, call_limit - data_calls)]:
                if "monid" in net.blocked:
                    break
                link_names = ("url", "videoUrl", "postUrl", "link", "permalink", "video_url", "post_url", "threadUrl")
                id_names = ("videoId", "postId", "id", "video_id", "post_id", "awemeId")
                identity = parent["source_id"].removeprefix("video:").removeprefix("t3_")
                names, target = (link_names, parent["url"]) if set(schema.get("properties", {})).intersection(link_names) else (id_names, identity)
                try:
                    params = monid_inputs(schema, [(names, target)], [(("limit", "count", "maxResults"), 8)])
                    payload, state = call("run", "comments", params)
                    statuses.append(state)
                    if state == "ok":
                        page = rows_at(payload, "", "comments", "items", "results", "data", "data.comments", "data.items", "data.results")
                        retrieved = research.iso(net.clock())
                        comments.append([row for item in page[:20] if (row := monid_row(provider, item, run, retrieved, parent))])
                except (ValueError, TypeError):
                    statuses.append("unavailable")
    status = "partial" if posts or "ok" in statuses else next(iter(statuses), "unavailable")
    return sample_order(posts, comments), status, tried, {"topic": run["topic"]}


def treg_social(provider, payload, run, retrieved):
    if provider == "x":
        rows = rows_at(payload, "tweets")
    elif provider == "meta":
        rows = [item for group in rows_at(payload, "results") for item in (group if isinstance(group, list) else [group])]
    else:
        rows = rows_at(payload, "output.data.reels" if provider == "instagram" else "output.data.posts")
    out = []
    for row in rows[:50]:
        if not isinstance(row, dict):
            continue
        limits = []
        if provider == "x":
            identifier = social_id(row.get("id"), r"[1-9][0-9]{0,24}")
            url, body = f"https://x.com/i/web/status/{identifier}", text(row.get("text"))
            published = period_at(row.get("createdAt"), retrieved)
            measures = count_measurements(row, {"Likes": ("likeCount",), "Replies": ("replyCount",), "Reposts": ("retweetCount",)})
            expected = run.get("language")
            if expected and row.get("lang") != expected:
                continue
        elif provider == "instagram":
            identifier = social_id(row.get("shortcode"), r"[A-Za-z0-9_-]{1,60}")
            url = f"https://www.instagram.com/reel/{identifier}/"
            body = text(row.get("caption")) or "Instagram Reel"
            published = period_at(row.get("createdUtc"), retrieved)
            measures = count_measurements(row, {"Likes": ("likes",), "Comments": ("comments",)})
            # The supplied views can include Facebook plays, so do not import them as Instagram metrics.
        elif provider == "linkedin":
            identifier = social_id(row.get("id"), r"[1-9][0-9]{0,24}")
            url, body = f"https://www.linkedin.com/feed/update/urn:li:activity:{identifier}/", text(row.get("text"))
            published = period_at(row.get("createdUtc"), retrieved)
            measures = count_measurements(row, {"Reactions": ("reactionCount",), "Comments": ("commentCount",)})
        else:
            identifier = social_id(row.get("ad_archive_id"), r"[0-9]{1,30}")
            url = "https://www.facebook.com/ads/library/?id=" + (identifier or "")
            snapshot = row.get("snapshot")
            if not isinstance(snapshot, dict):
                continue
            body = text(snapshot.get("caption")) or text(snapshot.get("cta_text"))
            copy = snapshot.get("body")
            body = text(copy.get("text") if isinstance(copy, dict) else copy) or body
            measures = []
            published = period_at(field(row, "start_date", "ad_delivery_start_time", "startDate"), retrieved)
            if published is None:
                limits.append("Ad start date was unavailable. Retained as undated creative context.")
        if not (identifier and body):
            continue
        if (provider != "meta" or published is not None) and not in_window(published, run["requested_window"]):
            continue
        signal = {"meta": "ad_creative", "instagram": "video"}.get(provider, "discussion")
        out.append(evidence(identifier, url, body[:160], body, signal, run, retrieved, published, measures, limits))
    return out


def tiktok_topics(payload, run, retrieved, targeted):
    research.require(isinstance(payload, dict) and payload.get("code") == 200 and isinstance(payload.get("data"), dict),
                     "TikHub returned no compatible search data")
    data = payload["data"]
    research.require(data.get("status_code", 0) == 0, "TikHub search was unsuccessful")
    if targeted and set(data) <= {"status_code", "status_msg", "log_id"}:
        return []
    rows = rows_at(data, "suggest_words", "sug_list", "suggestions", "word_list", "words", "keyword_list",
                   "query_list", "topic_list", "topics", "search_insights_list", "search_insights",
                   "search_insights.topics", "data.topic_list", "items")
    out = []
    for row in rows[:30]:
        if isinstance(row, dict):
            row = field(row, "word", "keyword", "query", "search_query", "suggest_word", "title", "name", "query_text")
        term = text(row)[:200]
        if not term:
            continue
        signal = "recommended_keyword" if targeted else "topic_group"
        query = urlencode({"q": term})
        out.append(evidence(f"tikhub:{signal}:{term.casefold()}", "https://www.tiktok.com/search?" + query,
                            term, "TikHub suggestion or Creator Search Insights topic at retrieval.", signal,
                            run, retrieved, limits=("No validated frequency or comparable historical measurement.",)))
    return out


def x_trending(payload, run, retrieved):
    research.require(isinstance(payload, dict) and payload.get("status") == "success", "X trend snapshot unavailable")
    observed = period_at(payload.get("created_at") or payload.get("as_of"), retrieved)
    place = text(payload.get("location")) or "supplier location unavailable"
    result = []
    for row in rows_at(payload, "trends")[:30]:
        if not isinstance(row, dict) or row.get("promoted") is True or not (name := text(row.get("name"))[:200]):
            continue
        rank = row.get("rank")
        rank_measurement = [{"name": "Trend rank", "value": rank, "kind": "index", "unit": "rank",
                             "window": dict(SNAPSHOT), "methodology": "Position in the supplied X trend snapshot."}]
        item = evidence("getxapi:trend:" + name.casefold(), "https://x.com/search?" + urlencode({"q": name}),
                        name, "Trend snapshot for " + place, "topic_group", run, retrieved,
                        measures=rank_measurement if type(rank) is int and rank > 0 else ())
        if item["measurements"]:
            item["metric_observed_at"] = observed
        result.append(item)
    return result


def treg_trends(net, provider, run, seed, region):
    property_name = "youtube" if provider == "youtube" else "web"
    period = trends_window(run["requested_window"], net.clock())
    query = query_url(seed, period, region, property_name=property_name)
    dates = parse_qs(urlsplit(query).query)["date"][0]
    args = {"engine": "google_trends", "q": seed, "date": dates, "data_type": "RELATED_QUERIES", "tz": 0}
    if region:
        args["geo"] = region
    if property_name == "youtube":
        args["gprop"] = "youtube"
    payload, status = net.treg_call("trends", query=args)
    if status != "ok":
        return [], status, []
    research.require(isinstance(payload, dict), "Unknown Google Trends response")
    echo = payload.get("search_parameters", {})
    research.require(echo.get("q") == seed and echo.get("date") == dates
                     and echo.get("data_type") == "RELATED_QUERIES" and (echo.get("geo") or None) == region
                     and (echo.get("gprop") == "youtube" if property_name == "youtube" else not echo.get("gprop")),
                     "Google Trends request scope not confirmed by the response")
    retrieved = research.iso(net.clock())
    scope = {"property": property_name, "seed": seed, "region": region, "actual_window": period,
             "retrieved_at": retrieved, "delivery": "treg_serpapi", "related_queries": payload.get("related_queries")}
    rows, _ = normalize_scopes([scope], net.clock(), property_name)
    result = [evidence(row["source_id"], row["url"], row["query"], "Google Trends related query for " + seed,
                       "typed_search", run, retrieved, measures=row["measurements"]) for row in rows]
    return result, "partial", [scope]


def treg_cursor(route, payload):
    if route == "x" and payload.get("has_more") is not False:
        return "cursor", payload.get("next_cursor")
    if route == "meta" and payload.get("is_result_complete") is not True:
        return "continuation_token", payload.get("continuation_token")
    if route in {"instagram", "linkedin"}:
        return "cursor", payload["output"]["data"].get("nextCursor")
    return None, None


def collect_treg(net, provider, route, run, maximum, youtube_seed, attempts):
    topic, region = run["topic"], run["region"]
    args, body = {}, None
    effective = {"topic": topic}
    if route == "trends":
        seed = topic or youtube_seed or research.CATALOG["categories"][0]["youtube"][0]
        if provider == "google_trends":
            region = run["public_scope"][provider]["region"]
            region = "US" if not region or region.casefold() == "tier-1" else region
        region = region.strip().upper() if region else None
        if region == "UK":
            region = "GB"
        if region in {"GLOBAL", "WORLDWIDE"}:
            region = None
        research.require((region is None or re.fullmatch(r"[A-Z]{2}", region)) and len(seed) <= 100 and "," not in seed,
                         "Use a single Trends seed and one country or Worldwide")
        rows, status, scopes = treg_trends(net, provider, run, seed, region)
        return rows, status, [{"seed": seed, "region": region}], {**effective, "region": region}, scopes
    if route == "csi":
        args = {"tab": "all", "limit": min(20, maximum), "offset": 0, "creator_source": "general_search"}
        if run["language"] in {"id", "de", "en", "es", "fr", "pt", "vi", "tr", "ar", "th", "ja", "ko"}:
            args["language_filters"] = effective["language"] = run["language"]
    elif route == "suggest":
        args = {"keyword": topic}
    elif route == "x":
        period = run["requested_window"]
        # Dates narrow the upstream query. The exact requested UTC interval is checked locally.
        since = research.timestamp(period["start_at"]).date()
        until = (research.timestamp(period["end_at"]) + timedelta(days=1, microseconds=-1)).date()
        language = run["language"]
        effective["language"] = language if language and re.fullmatch(r"[a-z]{2}", language) else None
        search = f"({topic}) since:{since} until:{until}"
        if effective["language"]:
            search += " lang:" + language
        args = {"q": search, "product": "Latest"}
    elif route == "x_trending":
        args = {"count": min(20, maximum)}
        if region and re.fullmatch(r"[A-Za-z]{2}", region):
            args["country"] = effective["region"] = region
    elif route == "meta":
        region = (run.get("meta_region") or region).strip().upper()
        effective["region"] = region
        body = {"keyword": topic, "country_code": region}
    else:
        body = {"query": topic}
    searched = [{"seed": topic, "region": effective.get("region"), "input": dict(body or args)}]
    observations, cursors = {}, set()
    status = "partial"
    for _ in range(attempts):
        payload, state = net.treg_call(route, query=args, body=body)
        if state != "ok" or payload is None:
            status = state if state != "ok" else "partial"
            break
        retrieved = research.iso(net.clock())
        try:
            if provider == "meta":
                research.require(isinstance(payload, dict) and payload.get("country_code") == effective["region"]
                                 and str(payload.get("query", "")).casefold() == topic.casefold(), "Meta searches need matching scope")
            if route == "x_trending":
                rows = x_trending(payload, run, retrieved)
            elif provider == "tiktok":
                rows = tiktok_topics(payload, run, retrieved, route == "suggest")
            else:
                rows = treg_social(provider, payload, run, retrieved)
            before = len(observations)
            for row in rows:
                observations.setdefault(row["source_id"], row)
            if len(observations) >= maximum or len(observations) == before or route not in brokers.TREG_PAGINATED:
                break
            name, cursor = treg_cursor(route, payload)
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 8192 or not cursor.isprintable() or cursor in cursors:
                break
            cursors.add(cursor)
            (args if body is None else body)[name] = cursor
        except (ValueError, KeyError, TypeError, AttributeError):
            status = "unavailable"
            break
    return list(observations.values()), "partial" if observations else status, searched, effective, []


def collect_route(net, broker, provider, details, run, maximum, community=None, youtube_seed=None):
    before = len(net.calls)
    filters, searched, scopes, history = {}, [], [], {}
    try:
        if broker == "pinterest":
            rows, status, searched, filters, history = pinterest.trends(net, details, run, maximum)
        elif provider == "pinterest":
            rows, status, searched, filters = pinterest.pins(net, broker, details, run, maximum)
        elif broker == "monid":
            rows, status, searched, filters = collect_monid(net, provider, run, maximum,
                                                           details["planned_data_calls"], community)
        else:
            rows, status, searched, filters, scopes = collect_treg(net, provider, details["endpoint"], run, maximum,
                                                                  youtube_seed, details["planned_attempts"])
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        rows, status = [], "unavailable"
    receipts = net.calls[before:]
    public_scopes = [{key: value for key, value in scope.items() if key != "related_queries"} for scope in scopes]
    adapter = {"pinterest": "pinterest_trends", "monid": "monid_free_social"}.get(broker)
    if broker == "treg":
        adapter = "treg_" + details["endpoint"]
    if broker == "monid" and provider == "pinterest":
        adapter = "monid_pinterest"
    reason = {"rate_limited": "The quota, balance or authorized Treg budget was exhausted.",
              "auth_required": "Check the saved API key in private settings.",
              "not_supported": "The broker rejected access, scope or the advertised free price.",
              "unavailable": "The broker response, schema or billing receipt could not be verified."}.get(status)
    if reason is None:
        reason = ("Bounded sample from the broker." if rows else "The sampled broker response had no usable records in scope.")
    dates = sorted(research.timestamp(row["published_at"]) for row in rows if row["published_at"]
                   and not (provider == "youtube" and row["signal_type"] == "video"))
    if scopes:
        period = scopes[0]["actual_window"]
    elif dates:
        end = min(research.timestamp(run["requested_window"]["end_at"]),
                  dates[-1] + timedelta(microseconds=1))
        period = research.window(dates[0], end, semantics="rolling")
    else:
        period = SNAPSHOT
    known_charge = sum(call["charged_micro_usd"] for call in receipts if call.get("charged_micro_usd") is not None)
    payload = {"schema_version": research.VERSION, "provider": provider, "adapter": adapter, "status": status,
               "reason": reason, "effective_filters": filters, "actual_window": period, "observations": rows,
               "limitations": ["Bounded sample. The time filter does not establish historical completeness."],
               "collection": {"external_calls": len(receipts), "new_paid_spending_usd": known_charge / 1_000_000, "searched": searched,
                              "broker_calls": receipts, "trends_scopes": public_scopes},
               "rights": {"storage_permitted": True, "basis": "Configured broker with permitted use for this route.",
                          "reference": brokers.TERMS[broker]}}
    if provider == "pinterest" and broker != "pinterest":
        payload["collection"]["upstream"] = "ScrapeCreators"
        payload["limitations"] = ["Keyword results are content samples without verified geography or search volume.",
                                  "Undated pins are snapshot context only."]
    if broker == "pinterest":
        payload["collection"]["keyword_history"] = history
        payload["limitations"] = ["Current trend lists and latest supplier changes. Weekly indices use independent keyword scales."]
    run["generated_at"] = research.iso(net.clock())
    # Broker charges are executable run receipts, never accepted as claimed costs in an input envelope.
    filter_run = {**run, "region": filters.get("region")} if provider == "google_trends" and scopes else run
    try:
        source = research.collect_import(payload, filter_run, maximum, max_external_calls=None, trusted_broker_receipts=True)
    except (ValueError, KeyError, TypeError, OSError):
        scopes = []
        source = research.collect_import({**payload, "status": "unavailable", "observations": [],
                                          "reason": "Broker observations failed the evidence contract."},
                                         run, maximum, max_external_calls=None, trusted_broker_receipts=True)
    source["provenance"]["mode"] = "live_broker_collection"
    source["usage"]["monid_wallet_micro_usd"] = known_charge if broker == "monid" else 0
    source["usage"]["monid_charge_unknown"] = any(call.get("endpoint") == brokers.MONID_PINTEREST["endpoint"]
                                                  and call.get("charged_micro_usd") is None for call in receipts)
    source["usage"]["treg_wallet_micro_usd"] = known_charge if broker == "treg" else 0
    source["usage"]["treg_charge_unknown"] = any(call["broker"] == "treg" and call["charged_micro_usd"] is None for call in receipts)
    return source, scopes


def collect_provider(net, provider, plan, run, maximum, *, community=None, youtube_seed=None):
    sources, trend_scopes = [], []
    for broker, details in plan.get(provider, {}).items():
        if details["ready"]:
            if provider == "pinterest" and broker != "pinterest":
                seeds = [row["title"] for source in sources for row in source["observations"]
                         if row["signal_type"] == "typed_search"]
                if not seeds:
                    seeds = [c["seeds"][0] for c in research.CATALOG["categories"]]
                # Both brokers use the same search upstream. Prefer fresh queries on broad runs.
                used = {entry.get("seed") for source in sources for entry in
                        source["provenance"].get("collection", {}).get("searched", []) if entry.get("status") == "ok"}
                details = {**details, "seeds": [seed for seed in seeds if seed not in used] or seeds}
            source, scopes = collect_route(net, broker, provider, details, run, maximum, community, youtube_seed)
            sources.append(source)
            trend_scopes.extend(scopes)
    return sources, trend_scopes


def merge_sources(primary, additions, maximum):
    if not additions:
        return primary
    sources = ([primary] if primary and primary.get("adapter") else []) + additions
    main = next((source for source in sources if source["observations"]), sources[0])
    result = {**main, "provenance": dict(main["provenance"]), "usage": dict(main["usage"])}
    for key in ("external_calls", "helper_http_attempts", "treg_wallet_micro_usd", "monid_wallet_micro_usd"):
        result["usage"][key] = sum(source["usage"].get(key, 0) for source in sources)
    result["usage"]["new_paid_spending_usd"] = (result["usage"]["treg_wallet_micro_usd"]
                                                     + result["usage"]["monid_wallet_micro_usd"]) / 1_000_000
    result["usage"]["monid_charge_unknown"] = any(source["usage"].get("monid_charge_unknown") for source in sources)
    result["usage"]["treg_charge_unknown"] = any(source["usage"].get("treg_charge_unknown", False) for source in sources)
    if len(sources) == 1:
        return result
    routes, identities = [], {}
    result["provenance"]["routes"] = routes
    result["observations"] = []
    for source in sources:
        routes.append({key: source[key] for key in ("adapter", "status", "reason", "actual_window", "effective_filters",
                                                      "unsupported_filters", "counts", "usage", "provenance")})
    for group in zip_longest(*(source["observations"] for source in sources)):
        for source, row in zip(sources, group):
            if row is None:
                continue
            identity = row["source_id"]
            if main["provider"] in {"instagram", "linkedin"} and row["signal_type"] != "comment":
                identity = urlsplit(row["url"]).path.rstrip("/").split("/")[-1].split(":")[-1]
            key = row["signal_type"], identity
            retained = identities.get(key)
            if retained is None:
                retained = {**row, "evidence_routes": []}
                identities[key] = retained
                result["observations"].append(retained)
            retained["evidence_routes"].append({"adapter": source["adapter"], "source_id": row["source_id"],
                                                "retrieved_at": row["retrieved_at"]})
            if retained["id"] != row["id"] or retained["measurements"] != row["measurements"]:
                retained["evidence_routes"][-1]["measurements"] = row["measurements"]
    rows = result["observations"]
    result["observations"] = rows[:maximum]
    keys = dict.fromkeys(key for source in sources for key in source["counts"])
    result["counts"] = {key: sum(source["counts"].get(key, 0) for source in sources) for key in keys}
    result["counts"]["unique_before_limit"] = len(rows)
    overlap = sum(len(source["observations"]) for source in sources) - len(rows)
    result["counts"]["cross_route_duplicates"] = overlap
    result["counts"]["duplicates"] += overlap
    result["counts"]["limited"] += max(0, len(rows) - maximum)
    result["counts"]["accepted"] = len(result["observations"])
    if rows:
        result["status"] = "partial" if any(source["status"] != "ok" for source in sources) or len(rows) > maximum else "ok"
        result["reason"] = "Combined bounded samples from multiple routes. See coverage and individual receipts."
    if len({str(source["actual_window"]) for source in sources if source["observations"]}) > 1:
        result["actual_window"] = None  # The exact per-route windows remain in provenance.
    if main["provider"] == "youtube":
        result["provenance"]["collection"] = {**main["provenance"].get("collection", {}), "trends_scopes": [
            scope for source in sources for scope in source["provenance"].get("collection", {}).get("trends_scopes", [])]}
    return result


def keyword_lookup(config, keyword, market, budget):
    keyword, market = keyword.strip(), market.strip().lower()
    research.require(0 < len(keyword) <= 100 and keyword.isprintable() and re.fullmatch(r"[a-z]{2}", market),
                     "Use one keyword and a two-letter country code.")
    if market == "gb":
        market = "uk"
    net = brokers.BrokerRun(config, budget)
    if not brokers.readiness(config, "treg")["ready"]:
        return {"status": "unconfigured", "signup": brokers.SIGNUP["treg"]}
    value, status = net.treg_call("seo", query={"source": market}, body={"keywords": [keyword]})
    data = next((row for row in value if isinstance(row, dict) and row.get("is_data_found") is True
                 and str(row.get("keyword", "")).casefold() == keyword.casefold()), None) if isinstance(value, list) else None
    metrics = {name: data[name] for name in ("volume", "cpc", "difficulty", "competition")
               if data and type(data.get(name)) in (int, float) and data[name] >= 0}
    return {"status": status if status != "ok" or metrics else "no_data", "source": "SE Ranking via Treg",
            "keyword": keyword, "country_database": market.upper(), "metrics": metrics, "calls": net.calls}
