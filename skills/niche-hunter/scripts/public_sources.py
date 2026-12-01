"""Bounded, credential-free App Store, Google Web Search and Hacker News observations."""

import csv
import json
import re
from datetime import date, datetime, time
from email.utils import parsedate_to_datetime
from html import unescape
from itertools import zip_longest
from math import ceil
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from research import (APP_REVIEW_APPS_PER_STOREFRONT, APP_REVIEW_PAGES_PER_APP, MAX_BYTES, UTC,
                      app_store_regions, iso, load_json, require, source_result, timestamp, window)
from reporting import compact
from youtube_trends import csv_queries, digest, metric, normalize_scopes


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, headers=None):
    request = Request(url, headers={"User-Agent": "Niche Hunter public data reader", **(headers or {})})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        data = response.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "Public response exceeds the size cap")
    return data


def load_trends_file(path):
    manifest = load_json(path)
    require(isinstance(manifest, dict), "Trends CSV descriptor must be an object")
    relative = Path(manifest["csv_file"])
    target = (path.parent / relative).resolve()
    require(not relative.is_absolute() and target.is_relative_to(path.parent.resolve())
            and target.suffix.lower() == ".csv", "CSV must be a relative file inside the descriptor directory")
    require(target.stat().st_size <= MAX_BYTES, "Trends CSV exceeds the size cap")
    return {**manifest, "csv": target.read_text(encoding="utf-8-sig")}


def observation(provider, key, url, title, summary, topic, retrieved, metrics, signal, published=None):
    return {"id": provider + ":" + digest(key), "source_id": key, "url": url, "title": title,
            "summary": summary, "topic_terms": [topic] if topic else [], "signal_type": signal,
            "quality": "verified_official", "published_at": published, "metric_observed_at": retrieved,
            "retrieved_at": retrieved, "limitations": [], "measurements": metrics}


def app_store(data, region, topic, retrieved, source, app_id=None):
    payload = json.loads(data)
    catalog = bool(topic or app_id)
    entries = payload["results"] if catalog else payload["feed"]["results"]
    require(isinstance(entries, list), "Expected an App Store results list")
    source["counts"]["received"] = len(entries)
    period = source["actual_window"]
    listings = source["provenance"]["listings"] = {}
    rows = []
    for position, entry in enumerate(entries, 1):
        item_id = str(entry.get("trackId", "")) if catalog else str(entry["id"])
        if app_id and item_id != app_id:
            continue
        require(re.fullmatch(r"[0-9]{1,20}", item_id), "Invalid App Store app ID")
        title = entry["trackName"] if catalog else entry["name"]
        require(isinstance(title, str) and title.strip(), "Missing App Store title")
        seller = entry.get("sellerName") or entry.get("artistName")
        category = entry.get("primaryGenreName")
        if not catalog and entry.get("genres"):
            category = entry["genres"][0].get("name")
        key = f"{region}:{item_id}"
        if key in listings:
            source["counts"]["duplicates"] += 1
            continue
        metrics = []
        if catalog:
            currency = entry.get("currency") or "unknown"
            price = entry.get("price")
            rating = entry.get("averageUserRating")
            count = entry.get("userRatingCount")
            require(isinstance(currency, str) and (currency == "unknown" or re.fullmatch(r"[A-Z]{3}", currency)),
                    "Invalid listing currency")
            require(price is None or (type(price) in (int, float) and 0 <= price < float("inf")), "Invalid listing price")
            require(rating is None or (type(rating) in (int, float) and 0 <= rating <= 5), "Invalid listing rating")
            require(count is None or (type(count) is int and count >= 0), "Invalid listing rating count")
            if not rating and count == 0:
                rating = None
            metrics = [metric("app_list_price", price, currency, "estimate", period, region,
                              "Storefront list price at retrieval; excludes subscriptions and in-app purchases."),
                       metric("app_rating", rating, "stars_out_of_5", "index", period, region,
                              "Average user rating returned by Apple at retrieval."),
                       metric("app_rating_count", count, "ratings", "count", period, region,
                              "Current aggregate rating count, without a requested-period breakdown.")]
        else:
            metrics = [metric("app_chart_position", position, "position", "index", period, region,
                              "Position in the retrieved Top Free feed; download counts are unavailable.")]
        listings[key] = {"seller": seller, "category": category, "version": entry.get("version"), "released_at": entry.get("releaseDate"),
                         "updated_at": entry.get("currentVersionReleaseDate")}
        summary = " · ".join(value for value in (seller, category) if isinstance(value, str) and value.strip())
        rows.append(observation("app_store", key, f"https://apps.apple.com/{region.lower()}/app/id{item_id}",
                                title, summary or "Public App Store listing.", topic if not app_id else None, retrieved, metrics, "app_listing"))
    return rows


def app_review_page(data, url):
    # Scope and timestamp handling informed by research-sources v0.2.1 (see NOTICE.md).
    feed = json.loads(data)["feed"]
    require(feed["id"]["label"] == url, "Review feed does not match the requested storefront and app")
    entries = feed.get("entry", [])
    if isinstance(entries, dict):
        entries = [entries]
    require(isinstance(entries, list), "Expected an App Store review list")
    return [entry for entry in entries if isinstance(entry, dict) and "im:rating" in entry and "content" in entry]


def app_store_reviews(run, source, attempts):
    listings = source["observations"]
    max_records = run["limits"]["max_records_per_provider"]
    targeted = bool(run.get("app_store_app_id"))
    if not listings or max_records <= (len(listings) if targeted else 1):
        return
    requested = run["requested_window"]
    start, end = (timestamp(requested[key]) for key in ("start_at", "end_at"))
    candidates = []
    review_candidates = listings if targeted else listings[:max(1, max_records // 2)]
    for region in app_store_regions(run["region"]):
        storefront = [row for row in review_candidates if row["source_id"].startswith(region + ":")]
        candidates.append(storefront[:APP_REVIEW_APPS_PER_STOREFRONT])
    samples = {}
    source["provenance"]["review_samples"] = samples
    source["provenance"]["review_window"] = requested
    apps = [row for group in zip_longest(*candidates) for row in group if row is not None]
    if not attempts:
        source["limitations"].append("The run budget reserved no requests for App Store reviews.")
        return

    reviews = {}
    finished = set()
    access_stopped = False
    for page in range(1, APP_REVIEW_PAGES_PER_APP + 1):
        for listing in apps:
            if not attempts or access_stopped:
                break
            listing_id = listing["source_id"]
            if listing_id in finished:
                continue
            region, app_id = listing_id.split(":")
            url = f"https://itunes.apple.com/{region.lower()}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json"
            sample = samples.setdefault(listing_id, {"attempts": 0, "rows_in_window": 0,
                                        "oldest_updated_at": None, "latest_updated_at": None,
                                        "reached_start": False, "status": "sampled", "urls": []})
            sample["attempts"] += 1
            sample["urls"].append(url)
            source["usage"]["helper_http_attempts"] += 1
            attempts -= 1
            try:
                entries = app_review_page(fetch(url, {"X-Apple-Store-Front": ",32"}), url)
            except HTTPError as error:
                error.close()
                sample.update(status="rate_limited" if error.code == 429 else "unavailable", http_status=error.code)
                access_stopped = error.code in {401, 403, 429}
                finished.add(listing_id)
                continue
            except (OSError, ValueError, KeyError, TypeError):
                sample["status"] = "unavailable"
                finished.add(listing_id)
                continue
            now = datetime.now(UTC)
            retrieved = iso(now)
            for entry in entries:
                source["counts"]["received"] += 1
                try:
                    updated = timestamp(entry["updated"]["label"])
                    review_id = entry["id"]["label"]
                    rating = entry["im:rating"]["label"]
                    title, text = entry["title"]["label"], entry["content"]["label"]
                    if (not re.fullmatch(r"[0-9]{1,30}", review_id) or not re.fullmatch(r"[1-5]", rating)
                            or updated > now or not isinstance(text, str) or not text.strip()):
                        continue
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
                stamp = iso(updated)
                sample["oldest_updated_at"] = min(sample["oldest_updated_at"] or stamp, stamp, key=timestamp)
                sample["latest_updated_at"] = max(sample["latest_updated_at"] or stamp, stamp, key=timestamp)
                if not start <= updated < end:
                    source["counts"]["outside_window"] += 1
                    continue
                key = f"{listing_id}:review:{review_id}"
                if key in reviews:
                    source["counts"]["duplicates"] += 1
                    continue
                summary = compact(text, 500)
                row = observation("app_store", key, listing["url"] + "?see-all=reviews",
                                  f"{listing['title']} · {compact(title, 100)}", summary,
                                  None if targeted else run["topic"], retrieved,
                                  [metric("app_review_rating", int(rating), "stars_out_of_5", "index",
                                          source["actual_window"], listing_id, "Rating on this individual review.")],
                                  "app_review")
                version = entry.get("im:version", {})
                row.update(review_updated_at=stamp, app_listing_id=listing["id"],
                           app_version=(compact(version.get("label") or "", 40) or None) if isinstance(version, dict) else None)
                reviews[key] = row
                sample["rows_in_window"] += 1
            oldest = sample["oldest_updated_at"]
            sample["reached_start"] = bool(oldest and timestamp(oldest) <= start)
            if not entries or sample["reached_start"]:
                finished.add(listing_id)

    source["limitations"].append("Written reviews are a sample of the public feed, using its update timestamps. Coverage and counts are recorded per app and storefront.")
    if reviews:
        ordered = sorted(reviews.values(), key=lambda row: timestamp(row["review_updated_at"]), reverse=True)
        fewer_listings = len(listings) if targeted else min(len(listings), max(max_records // 2, max_records - len(ordered)))
        selected = listings[:fewer_listings]
        retained = {row["id"] for row in selected}
        eligible = [row for row in ordered if row["app_listing_id"] in retained]
        source["observations"] = selected + eligible[:max_records - len(selected)]
        source["counts"]["limited"] += len(listings) + len(ordered) - len(source["observations"])
        source["counts"]["accepted"] = len(source["observations"])


HN_API = "https://hn.algolia.com/api/v1"
HN_ITEM = "https://news.ycombinator.com/item?id="


def hn_request(url, source):
    source["usage"]["helper_http_attempts"] += 1
    try:
        return json.loads(fetch(url)), {"status": "sampled"}
    except HTTPError as error:
        error.close()
        return None, {"status": "rate_limited" if error.code == 429 else "unavailable", "http_status": error.code}
    except (OSError, ValueError):
        return None, {"status": "unavailable"}


def hn_observation(item, source, start, end, retrieved, seen, story=None):
    source["counts"]["received"] += 1
    item_id = str(item.get("id" if story else "objectID", ""))
    created = item.get("created_at_i")
    if not re.fullmatch(r"[0-9]{1,15}", item_id):
        return None
    try:
        # Algolia item trees may provide ISO timestamps where search hits provide Unix seconds.
        published = datetime.fromtimestamp(created, UTC) if type(created) is int else timestamp(item["created_at"])
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError):
        return None
    if not start <= published < end:
        source["counts"]["outside_window"] += 1
        return None
    if item_id in seen:
        source["counts"]["duplicates"] += 1
        return None
    body = item.get("text" if story else "story_text")
    summary = compact(unescape(re.sub(r"<[^>]*>", " ", body)), 500) if isinstance(body, str) else ""
    title = f"Comment on {story['title']}" if story else item.get("title")
    if not isinstance(title, str) or not title.strip() or (story and not summary):
        return None
    seen.add(item_id)
    measurements = []
    for field, name in (("points", "hn_points"), ("num_comments", "hn_comment_count")) if not story else ():
        value = item.get(field)
        if type(value) is int and value >= 0:
            snapshot = {"start_at": None, "end_at": None, "timezone": "UTC", "semantics": "snapshot"}
            measurements.append(metric(name, value, field, "count", snapshot, "hacker_news",
                                       "Count observed at retrieval in the Algolia index."))
    row = observation("hacker_news", item_id, HN_ITEM + item_id, compact(title, 160),
                      summary or "Hacker News discussion.", source["effective_filters"]["topic"],
                      retrieved, measurements, "comment" if story else "discussion",
                      iso(published))
    row["quality"] = "proxy_content_signal"
    if story:
        row["parent_story_id"] = story["source_id"]
    return row


def hn_comments(tree, story, source, start, end, seen, receipt, maximum):
    if not isinstance(tree, dict) or str(tree.get("id")) != story["source_id"] or not isinstance(tree.get("children"), list):
        receipt["status"] = "unavailable"
        return []
    stack = list(reversed(tree["children"]))
    retrieved = iso(datetime.now(UTC))
    rows = []
    while stack and len(rows) < maximum:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if isinstance(node.get("children"), list):
            stack.extend(reversed(node["children"]))
        row = hn_observation(node, source, start, end, retrieved, seen, story)
        if row:
            rows.append(row)
    receipt.update(retained=len(rows), truncated=bool(stack))
    return rows


def hacker_news(run, source, attempts):
    source.update(adapter="algolia_hacker_news", effective_filters={"topic": run["topic"], "region": None, "language": None},
                  unsupported_filters=[field for field in ("region", "language") if run[field]])
    if run["offline"] or not attempts:
        source.update(status="unavailable", reason="Hacker News needs a live public request.")
        return source
    requested = run["requested_window"]
    start, end = (timestamp(requested[key]) for key in ("start_at", "end_at"))
    maximum = run["limits"]["max_records_per_provider"]
    if thread_id := run.get("hacker_news_thread"):
        url = f"{HN_API}/items/{thread_id}"
        tree, outcome = hn_request(url, source)
        receipt = {"story_id": thread_id, "url": url, "retained": 0, **outcome}
        source["provenance"] = {"mode": "public_https", "scope": "known_thread", "threads": [receipt]}
        if outcome["status"] != "sampled":
            source.update(status=outcome["status"], reason="The requested Hacker News thread could not be read.")
            return source
        if not isinstance(tree, dict) or str(tree.get("id")) != thread_id or tree.get("type") not in {None, "story"}:
            receipt["status"] = "not_supported"
            source.update(status="not_supported", reason="The specified Hacker News ID did not resolve to a story.")
            return source
        title = tree.get("title")
        if not isinstance(title, str) or not title.strip() or not isinstance(tree.get("children"), list):
            receipt["status"] = "unavailable"
            source.update(status="unavailable", reason="The Hacker News story response was incomplete.")
            return source
        title = compact(title, 160)
        receipt["title"] = title
        source["effective_filters"]["topic"] = None
        if run["topic"]:
            source["unsupported_filters"].append("topic")
        retrieved = iso(datetime.now(UTC))
        source["provenance"]["retrieved_at"] = retrieved
        seen = set()
        story = hn_observation({**tree, "objectID": thread_id, "story_text": tree.get("text")}, source,
                               start, end, retrieved, seen)
        rows = [story] if story else []
        rows += hn_comments(tree, {"source_id": thread_id, "title": title}, source, start, end,
                            seen, receipt, min(20, maximum - len(rows)))
        source.update(actual_window=requested, observations=rows, coverage="sampled", status="partial",
                      reason="Sampled the specified Hacker News thread." if rows else
                             "No dated story or comments in the requested interval.")
        source["limitations"] = ["One caller-selected story with a bounded comment sample. The story is context for replies when it predates the requested interval.",
                                 "Publication dates describe this thread; the result does not measure activity across Hacker News."]
        source["counts"]["accepted"] = len(rows)
        return source

    topic = run["topic"]
    params = {"tags": "story" if topic else "(ask_hn,show_hn)",
              "numericFilters": f"created_at_i>={ceil(start.timestamp())},created_at_i<{ceil(end.timestamp())}",
              "hitsPerPage": min(maximum, 30)}
    if topic:
        params["query"] = topic
    url = HN_API + "/search_by_date?" + urlencode(params)
    source["provenance"] = {"mode": "public_https", "url": url, "threads": [],
                            "search_tags": params["tags"], "queries": [topic] if topic else []}
    payload, search = hn_request(url, source)
    source["provenance"]["search"] = search
    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        if search["status"] == "sampled":
            search["status"] = "unavailable"
        detail = f"HTTP {search['http_status']}" if "http_status" in search else "network or response failure"
        source.update(status=search["status"], reason=f"Hacker News search unavailable from Algolia ({detail}).")
        return source
    retrieved = iso(datetime.now(UTC))
    source["provenance"]["retrieved_at"] = retrieved
    seen = set()
    stories, comments = [], []
    for hit in payload["hits"]:
        if isinstance(hit, dict):
            row = hn_observation(hit, source, start, end, retrieved, seen)
            if row:
                stories.append(row)

    limited_stories = stories[:max(1, maximum // 2)] if attempts > 1 and maximum > 1 else stories
    for story in limited_stories[:attempts - 1] if maximum > 1 else ():
        thread_url = f"{HN_API}/items/{story['source_id']}"
        tree, outcome = hn_request(thread_url, source)
        receipt = {"story_id": story["source_id"], "url": thread_url, "retained": 0, **outcome}
        source["provenance"]["threads"].append(receipt)
        if outcome["status"] != "sampled":
            break
        comments.extend(hn_comments(tree, story, source, start, end, seen, receipt, 5))

    comment_slots = min(len(comments), maximum // 2)
    rows = stories[:maximum - comment_slots] + comments[:comment_slots]
    source.update(actual_window=requested, observations=rows, coverage="sampled", status="partial",
                  reason="Sample of Hacker News discussions in the requested interval." if rows else
                         "No matching dated Hacker News discussions in the sampled search page.")
    source["limitations"] = ["One search page and a bounded comment sample. Points and comment counts are current snapshots.",
                             "The search did not collect a preceding interval for comparison."]
    if any(item["status"] != "sampled" for item in source["provenance"]["threads"]):
        source["limitations"].append("One or more selected Hacker News threads could not be read.")
    source["counts"].update(accepted=len(rows), limited=len(stories) + len(comments) - len(rows))
    return source


def trends_rss(data, region, topic, retrieved, source):
    require(not re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data, re.I), "RSS declarations are unsupported")
    root = ElementTree.fromstring(data.decode("utf-8-sig"))
    channel = root.find("channel")
    require(root.tag == "rss" and channel is not None, "Expected Google Trends RSS")
    entries = channel.findall("item")
    source["counts"]["received"] = len(entries)
    source["counts"]["topic_filtered"] = 0
    tokens = set(re.findall(r"\w+", topic.casefold())) if topic else set()
    rows, seen = [], set()
    for entry in entries:
        title = (entry.findtext("title") or "").strip()
        published = parsedate_to_datetime(entry.findtext("pubDate", ""))
        require(title and published.tzinfo is not None and published <= timestamp(retrieved), "Invalid RSS trend item")
        if topic and (not tokens or not tokens.issubset(re.findall(r"\w+", title.casefold()))):
            source["counts"]["topic_filtered"] += 1
            continue
        key = digest([region, title.casefold(), iso(published)])
        if key in seen:
            source["counts"]["duplicates"] += 1
            continue
        seen.add(key)
        traffic = next((node.text for node in entry if node.tag.rsplit("}", 1)[-1] == "approx_traffic"), "") or ""
        lower = re.fullmatch(r"([0-9][0-9,]{0,15})\+", traffic.strip())
        metrics = [metric("trends_rss_traffic", int(lower[1].replace(",", "")) if lower else None,
                          "searches", "range_lower", source["actual_window"], region,
                          "Lower bound of the published traffic bucket; RSS measurement interval is unspecified.")]
        rows.append(observation("google_trends", key, "https://trends.google.com/trending?" + urlencode({"geo": region}),
                                title, "Trending Now snapshot.", topic, retrieved, metrics, "topic_group", iso(published)))
    return rows


def trends_csv(data, run, source):
    require(isinstance(data, dict) and data.get("property") == "web", "Use a Google Trends Web Search CSV descriptor")
    seed = data["seed"]
    require(isinstance(seed, str) and 0 < len(seed.strip()) <= 100, "Use a single Trends seed of at most 100 characters")
    require("," not in seed, "Use a single Trends seed")
    seed = seed.strip()
    region = data.get("region")
    category = data.get("category", 0)
    require(region is None or (isinstance(region, str) and re.fullmatch(r"[A-Z]{2}(?:-[A-Z0-9]{1,6})?", region)),
            "Use the actual Trends region or omit it for worldwide coverage")
    require(type(category) is int and 0 <= category <= 999999, "Use the numeric category of the export")
    if (run["topic"] and run["topic"].casefold() != seed.casefold()) or (run["region"] and run["region"].upper() != region):
        source.update(status="not_supported", reason="The CSV seed or region does not match the requested scope.")
        return []
    start, end = (datetime.combine(date.fromisoformat(data[key]), time(), UTC) for key in ("start", "end"))
    retrieved = timestamp(data["retrieved_at"])
    require(start < end <= retrieved <= datetime.now(UTC), "CSV dates or retrieval time are invalid")
    period = window(start, end)
    require(isinstance(data["csv"], str) and len(data["csv"].encode("utf-8")) <= MAX_BYTES, "Trends CSV exceeds the size cap")
    queries = csv_queries(data["csv"])
    records, scopes = normalize_scopes([{"property": "web", "seed": seed, "region": region, "category": category,
                                         "actual_window": period, "retrieved_at": iso(retrieved),
                                         "delivery": "google_trends_csv", "related_queries": queries}],
                                       retrieved, property_name="web")
    source.update(actual_window=period, effective_filters={"topic": seed, "region": region, "language": None})
    source["provenance"].update(scopes=scopes, labels={row["source_id"]: row["labels"] for row in records})
    source["counts"]["received"] = len(records)
    return [observation("google_trends", row["source_id"], row["url"], row["query"], "Related Google Web Search query.",
                        seed, row["retrieved_at"], row["measurements"], "typed_search") for row in records]


def collect_public(run, source, csv_input=None, *, attempts=1):
    if source["provider"] == "hacker_news":
        return hacker_news(run, source, attempts)
    run = {**run, **run.get("public_scope", {}).get(source["provider"], {})}
    if source["provider"] == "app_store" and run.get("app_store_app_id"):
        run["topic"] = None
    if source["provider"] != "app_store":
        region = run["region"]
        if (not region and csv_input is None) or (region and region.strip().lower() == "tier-1"):
            region = "US"
        if region and region.strip().upper() == "UK":
            region = "GB"
        run["region"] = region
        return collect_public_scope(run, source, csv_input)

    regions = app_store_regions(run["region"])
    review_attempts = max(0, attempts - len(regions))
    if len(regions) == 1 or run["offline"]:
        collect_public_scope({**run, "region": regions[0]}, source)
        app_store_reviews(run, source, review_attempts)
        return source

    scoped = [collect_public_scope({**run, "region": region}, source_result("app_store", run)) for region in regions]
    limit = min(run["limits"]["max_records_per_provider"], 20)
    candidates = [row for pair in zip_longest(*(item["observations"] for item in scoped)) for row in pair if row is not None]
    rows = candidates[:limit]
    available = [item for item in scoped if item["status"] == "partial"]
    failed = [item for item in scoped if item["status"] != "partial"]
    source["counts"] = {key: sum(item["counts"][key] for item in scoped) for key in source["counts"]}
    source["counts"].update(accepted=len(rows), limited=source["counts"]["limited"] + len(candidates) - len(rows))
    source["usage"]["helper_http_attempts"] = sum(item["usage"]["helper_http_attempts"] for item in scoped)
    listings = {key: metadata for item in available for key, metadata in item["provenance"].get("listings", {}).items()}
    source["provenance"] = {"mode": "public_https", "storefronts": [
        {"region": region, "status": item["status"], "reason": item["reason"],
         "url": item["provenance"].get("url"), "retrieved_at": item["provenance"].get("retrieved_at")}
        for region, item in zip(regions, scoped)],
        "listings": {row["source_id"]: listings[row["source_id"]] for row in rows}}
    source.update(adapter=scoped[0]["adapter"], observations=rows,
                  effective_filters={"topic": run["topic"], "regions": [region for region, item in zip(regions, scoped)
                                                                         if item in available], "language": None},
                  unsupported_filters=["language"] if run["language"] else [])
    if available:
        reason = ("Current storefront sample. Listing metrics are storefront-specific."
                  if rows else "No matching App Store listings in the available storefronts.")
        source.update(status="partial", actual_window=available[0]["actual_window"], coverage="sampled",
                      reason=reason,
                      limitations=available[0]["limitations"] + ["Default US and UK samples use separate storefronts."])
    else:
        statuses = {item["status"] for item in failed}
        source.update(status=statuses.pop() if len(statuses) == 1 else "unavailable",
                      reason="The requested App Store storefront snapshots could not be collected.")
    app_store_reviews(run, source, review_attempts)
    return source


def collect_public_scope(run, source, csv_input=None):
    provider = source["provider"]
    region, topic = run["region"], run["topic"]
    use_csv = provider == "google_trends" and csv_input is not None
    app_id = run.get("app_store_app_id") if provider == "app_store" else None
    adapter = "itunes_lookup" if app_id else "itunes_search" if topic else "apple_top_free"
    source.update(adapter=("google_trends_web_csv" if use_csv else "google_trends_rss") if provider == "google_trends" else adapter)
    source["provenance"] = {"mode": "permitted_csv" if use_csv else "public_https"}
    try:
        if use_csv:
            data = load_trends_file(csv_input) if isinstance(csv_input, Path) else csv_input
            rows = trends_csv(data, run, source)
            if source["status"] == "not_supported":
                return source
            source["limitations"] = ["Top and Rising apply to the supplied seed, region, category and CSV interval only."]
        else:
            if run["offline"]:
                source["reason"] = "Offline mode requires a Google Trends CSV; App Store needs a live request."
                return source
            if not region or not re.fullmatch(r"[A-Za-z]{2}", region):
                source.update(status="not_supported", reason="Supply a two-letter country code for this public source.")
                return source
            region = region.upper()
            maximum = min(run["limits"]["max_records_per_provider"], 20)
            if app_id:
                url = "https://itunes.apple.com/lookup?" + urlencode({"id": app_id, "country": region})
                source["provenance"]["app_id"] = app_id
            elif provider == "app_store" and topic:
                require(len(topic) <= 100, "Use an App Store search term of at most 100 characters")
                url = "https://itunes.apple.com/search?" + urlencode({"term": topic, "country": region,
                                                                      "entity": "software", "limit": maximum})
            elif provider == "app_store":
                url = f"https://rss.marketingtools.apple.com/api/v2/{region.lower()}/apps/top-free/{10 if maximum <= 10 else 25}/apps.json"
            else:
                url = "https://trends.google.com/trending/rss?" + urlencode({"geo": region})
            source["provenance"]["url"] = url
            source["usage"]["helper_http_attempts"] += 1
            data = fetch(url)
            retrieved = iso(datetime.now(UTC))
            source.update(actual_window={"start_at": None, "end_at": None, "timezone": "UTC", "semantics": "snapshot"},
                          effective_filters={"topic": topic, "region": region, "language": None})
            source["provenance"]["retrieved_at"] = retrieved
            if provider == "app_store":
                rows = app_store(data, region, topic, retrieved, source, app_id)
                source["limitations"] = ["Current storefront sample; historical ranking, installs and search volume are unavailable."]
            else:
                rows = trends_rss(data, region, topic, retrieved, source)
                source["limitations"] = ["Latest regional RSS snapshot; the feed does not specify its measurement interval.",
                                         "Topic filtering uses words in the returned titles; the feed is not Explore keyword search."]
        limit = min(run["limits"]["max_records_per_provider"], 20) if provider == "app_store" else run["limits"]["max_records_per_provider"]
        source["observations"] = rows[:limit]
        source["counts"].update(accepted=len(source["observations"]), limited=max(0, len(rows) - limit))
        source["unsupported_filters"] = ["language"] if run["language"] else []
        exact = use_csv and source["actual_window"] == run["requested_window"] and len(rows) <= limit and not run["language"]
        if app_id and not rows:
            source.update(status="not_supported", coverage="sampled",
                          reason="Apple did not return this app in the selected storefront.")
            return source
        source.update(status="ok" if rows and exact else "partial", coverage="sampled",
                      reason=(source["limitations"][0] if rows else "No matching observations in this source sample."))
    except HTTPError as error:
        error.close()
        source.update(status="rate_limited" if error.code == 429 else "unavailable", reason=f"Public source HTTP {error.code}; no retry.")
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, csv.Error, ElementTree.ParseError) as error:
        source.update(status="unavailable", reason=f"Public source request or format failed ({type(error).__name__}).")
    return source
