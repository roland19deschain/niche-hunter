#!/usr/bin/env python3
"""Collect bounded X, Instagram and LinkedIn samples through approved APIs."""

import getpass
import json
import os
import re
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, quote_plus, urlencode, urlsplit
from urllib.request import Request

from meta_ads import fetch
from research import UTC, VERSION, iso, parameters, parser as research_parser, require, timestamp, window
from setup_access import SetupParser, read_config, write_config
from youtube import prepare_output

ROUTES = {"x": "x_api_v2", "instagram": "instagram_graph_api", "linkedin": "linkedin_community_management"}
ATTEMPTS = {"x": 2, "instagram": 2, "linkedin": 2}
NAMES = {"x": "X", "instagram": "Instagram", "linkedin": "LinkedIn"}
TOKEN = re.compile(r"[A-Za-z0-9._~+/%=-]{8,4096}")
ID = re.compile(r"[1-9][0-9]{0,24}")
VERSION_ID = re.compile(r"20[0-9]{2}(?:0[1-9]|1[0-2])")
POST_URN = re.compile(r"urn:li:(?:share|ugcPost):[1-9][0-9]{0,24}")
HASHTAG = re.compile(r"\w{1,100}", re.UNICODE)
IG_PUBLIC_FIELDS = "id,caption,media_type,permalink,like_count,comments_count"
IG_FIELDS = IG_PUBLIC_FIELDS + ",timestamp"
X_FIELDS = "created_at,public_metrics"
SNAPSHOT = {"start_at": None, "end_at": None, "timezone": "UTC", "semantics": "snapshot"}
LIMITATIONS = {
    "x": "Recent search and replies cover at most the last seven days. Public counters are observed now.",
    "instagram": "Hashtag recent media and authorized account media are bounded samples. Meta may omit metrics or media. Hashtag results have at most 24 hours of recent coverage.",
    "linkedin": "Posts and comments cover a bounded sample accessible to the approved organization or app. There is no platform-wide search.",
}


def access_missing(provider, settings):
    name = NAMES[provider]
    missing = []
    if not isinstance(settings.get("token"), str) or not TOKEN.fullmatch(settings["token"]):
        missing.append(f"{name} access token")
    if settings.get("approved") is not True:
        missing.append(f"approved {name} use and retention" + (" and authorization to consume API credits" if provider == "x" else ""))
    account = settings.get("account_id")
    if provider in {"instagram", "linkedin"} and (not isinstance(account, str) or not ID.fullmatch(account)):
        missing.append("Instagram professional account ID" if provider == "instagram" else "LinkedIn organization ID")
    version = settings.get("api_version")
    if provider == "linkedin" and (not isinstance(version, str) or not VERSION_ID.fullmatch(version)):
        missing.append("supported LinkedIn API version (YYYYMM)")
    return missing


def scope(provider, topic, target):
    require(target is None or isinstance(target, str) and 0 < len(target) <= 150, "Use a valid provider target.")
    if provider == "x":
        if target:
            url = urlsplit(target)
            if url.scheme == "https" and url.netloc in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
                match = re.fullmatch(r"/(?:[A-Za-z0-9_]+/status|i/web/status)/([1-9][0-9]{0,24})/?", url.path)
                require(match, "Use a public X post URL or a typed target.")
                return "post", match[1]
            kind, _, value = target.partition(":")
            require(kind in {"post", "thread", "timeline"} and ID.fullmatch(value),
                    "Use post:ID, thread:ID or timeline:USER_ID for X.")
            return kind, value
        require(topic and len(topic) <= 256, "Supply one X search expression or a post, thread or timeline target.")
        return "search", topic
    if provider == "instagram":
        if target == "account" or not target and not topic:
            return "account", None
        if target and target.startswith("media:"):
            value = target.removeprefix("media:")
            require(ID.fullmatch(value), "Use media:ID for one authorized Instagram media item.")
            return "media", value
        tag = (target or topic).removeprefix("#")
        require(HASHTAG.fullmatch(tag), "Supply one Instagram hashtag, account or media:ID.")
        return "hashtag", tag
    if target and target != "organization":
        require(POST_URN.fullmatch(target), "Use a LinkedIn post URN (urn:li:share:ID or urn:li:ugcPost:ID).")
        return "post", target
    return "organization", None


def collect(provider, run, settings, *, target=None, maximum=20, transport=None, clock=None):
    """Return one normalized envelope. Transport and clock can be supplied for offline checks."""
    require(1 <= maximum <= 100, "Use 1 to 100 social observations.")
    transport = transport or fetch
    clock = clock or (lambda: datetime.now(UTC))
    details = {"external_calls": 0, "new_paid_spending_usd": 0}
    output = {"provider": provider, "adapter": ROUTES[provider], "schema_version": VERSION,
              "collection": details, "observations": []}
    if access_missing(provider, settings):
        return dict(output, status="auth_required", reason=f"Configure approved {NAMES[provider]} access in private settings.")
    topic = run["topic"]
    kind, term = scope(provider, topic, target)
    token = settings["token"]
    secret_forms = {token, quote(token, safe=""), quote_plus(token)}
    require(not any(secret in (value or "") for secret in secret_forms for value in (topic, target)),
            "Use provider inputs without credentials.")
    start = timestamp(run["requested_window"]["start_at"])
    end = timestamp(run["requested_window"]["end_at"])
    if run["hunt_mode"] == "trend_hunt":
        start = timestamp(run["baseline_window"]["start_at"])
    after, before = start, end
    current = clock().replace(microsecond=0)
    if provider == "x" and kind in {"search", "thread"}:
        after, before = max(after, current - timedelta(days=7) + timedelta(seconds=30)), min(before, current - timedelta(seconds=10))
    hashtag_snapshot = provider == "instagram" and kind == "hashtag"
    if hashtag_snapshot and end > current - timedelta(hours=24) and start < current:
        after, before = current - timedelta(hours=24), current
    elif hashtag_snapshot:
        after = before
    if after >= before:
        return dict(output, status="not_supported", reason=f"The requested window does not overlap this {NAMES[provider]} route's available window.")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if provider == "linkedin":
        headers.update({"LinkedIn-Version": settings["api_version"], "X-Restli-Protocol-Version": "2.0.0"})
        if kind == "organization":
            headers["X-RestLi-Method"] = "FINDER"
    request_failures = []

    def request(url, **params):
        require(details["external_calls"] < ATTEMPTS[provider], "The social API call budget is exhausted.")
        details["external_calls"] += 1
        query = "?" + urlencode(params) if params else ""
        try:
            response = transport(Request(url + query, headers=headers))
            if isinstance(response, dict) and "error" not in response:
                return response
            request_failures.append("unavailable")
        except HTTPError as error:
            error.close()
            request_failures.append("rate_limited" if error.code == 429 else
                                    "auth_required" if error.code in {401, 403} else "unavailable")
        except (URLError, OSError, ValueError):
            request_failures.append("unavailable")
        return {}

    def page(response, field):
        value = response.get(field, [])
        if not isinstance(value, list):
            request_failures.append("unavailable")
            return []
        return [row for row in value if isinstance(row, dict)]

    def text(value):
        if not isinstance(value, str):
            return ""
        for secret in secret_forms:
            value = value.replace(secret, "[redacted]")
        return " ".join(value.split())[:240]

    candidates = []
    details["scope"] = kind
    if term:
        details["search_terms" if kind == "search" else "targets"] = [term]
    if provider == "x":
        details["uses_authorized_api_credits"] = True
        root = "https://api.x.com/2"
        if kind in {"post", "thread"}:
            post = request(f"{root}/tweets/{term}", **{"tweet.fields": X_FIELDS}).get("data")
            if isinstance(post, dict):
                candidates.append((post, "discussion"))
                if kind == "thread" and (not topic or topic.casefold() in text(post.get("text")).casefold()):
                    replies = page(request(f"{root}/tweets/search/recent", query=f"conversation_id:{term} -is:retweet",
                                      start_time=iso(after), end_time=iso(before), max_results=max(10, maximum),
                                      **{"tweet.fields": X_FIELDS}), "data")
                    candidates.extend((row, "comment") for row in replies if isinstance(row, dict))
        else:
            url = f"{root}/users/{term}/tweets" if kind == "timeline" else f"{root}/tweets/search/recent"
            params = {"exclude": "retweets"} if kind == "timeline" else {"query": term}
            rows = page(request(url, **params, start_time=iso(after), end_time=iso(before), max_results=max(10, maximum),
                           **{"tweet.fields": X_FIELDS}), "data")
            candidates.extend((row, "discussion") for row in rows if isinstance(row, dict))
    elif provider == "instagram":
        root = "https://graph.facebook.com/v27.0/"
        account = settings["account_id"]
        if kind == "hashtag":
            details["hashtag"] = term
            matches = page(request(root + "ig_hashtag_search", user_id=account, q=term), "data")
            hashtag_id = matches[0].get("id", "") if matches else ""
            if ID.fullmatch(str(hashtag_id)):
                rows = page(request(root + f"{hashtag_id}/recent_media", user_id=account, fields=IG_PUBLIC_FIELDS,
                                    limit=min(50, maximum)), "data")
            else:
                rows = []
        elif kind == "media":
            rows = [request(root + term, fields=IG_FIELDS)]
        else:
            rows = page(request(root + f"{account}/media", fields=IG_FIELDS, limit=min(50, maximum)), "data")
        candidates.extend((row, "video" if row.get("media_type") == "VIDEO" else "discussion")
                          for row in rows if isinstance(row, dict))
    else:
        root = "https://api.linkedin.com/rest/"
        if kind == "post":
            posts = [request(root + "posts/" + quote(term, safe=""))]
        else:
            posts = page(request(root + "posts", q="author", author=f"urn:li:organization:{settings['account_id']}",
                                 sortBy="CREATED", count=min(20, maximum)), "elements")
            headers.pop("X-RestLi-Method")
        candidates.extend((row, "discussion") for row in posts if isinstance(row, dict))
        parent = next((row["id"] for row in posts if isinstance(row, dict) and
                       POST_URN.fullmatch(str(row.get("id"))) and
                       (not topic or topic.casefold() in text(row.get("commentary")).casefold())), None)
        if parent and maximum > 1:
            replies = page(request(root + f"socialActions/{quote(parent, safe='')}/comments",
                                   count=min(20, maximum)), "elements")
            candidates.extend(({**row, "parent_urn": parent}, "comment") for row in replies if isinstance(row, dict))

    seen = set()
    for row, signal in candidates:
        identifier = str(row.get("id", ""))
        measures, body, metrics = [], "", {}
        if provider == "x" and ID.fullmatch(identifier):
            link = f"https://x.com/i/web/status/{identifier}"
            body = text(row.get("text"))
            publication = row.get("created_at")
            metrics = {"Likes": "like_count", "Reposts": "retweet_count", "Replies": "reply_count"}
            counts = row.get("public_metrics") or {}
        elif provider == "instagram" and ID.fullmatch(identifier):
            link = row.get("permalink", "")
            if not isinstance(link, str) or not re.fullmatch(r"https://www\.instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+/?", link):
                continue
            body = text(row.get("caption")) or "Instagram media"
            publication = row.get("timestamp")
            metrics = {"Likes": "like_count", "Comments": "comments_count"}
            counts = row
        elif provider == "linkedin":
            urn = row.get("parent_urn") if signal == "comment" else identifier
            if not POST_URN.fullmatch(str(urn)) or (signal == "comment" and not ID.fullmatch(identifier)):
                continue
            link = f"https://www.linkedin.com/feed/update/{urn}/"
            if signal == "comment":
                identifier = f"{urn}:comment:{identifier}"
                message, created = row.get("message"), row.get("created")
                if not isinstance(message, dict) or not isinstance(created, dict):
                    continue
                body = text(message.get("text"))
                publication = created.get("time")
                counts = row.get("likesSummary")
                metrics = {"Likes": "totalLikes"}
            else:
                body = text(row.get("commentary"))
                publication = row.get("publishedAt")
        else:
            continue
        if not body or identifier in seen or any(secret in identifier or secret in link for secret in secret_forms):
            continue
        inherited_scope = signal == "comment" or (provider, kind) in {("x", "search"), ("instagram", "hashtag")}
        if topic and not inherited_scope and topic.casefold() not in body.casefold():
            continue
        try:
            published = (datetime.fromtimestamp(publication / 1000, UTC) if type(publication) is int
                         else timestamp(publication) if isinstance(publication, str) else None)
        except (OverflowError, OSError, ValueError):
            continue
        if not hashtag_snapshot and (published is None or not after <= published < before):
            continue
        seen.add(identifier)
        retrieved = iso(clock())
        for label, field in metrics.items():
            value = counts.get(field) if isinstance(counts, dict) else None
            if type(value) is int and value >= 0:
                measures.append({"name": label, "unit": label.lower(), "kind": "count", "value": value,
                                 "methodology": "Public counter at retrieval.", "window": SNAPSHOT})
        output["observations"].append({"source_id": identifier, "url": link, "title": body[:160], "summary": body,
                                       "topic_terms": [topic] if topic else [], "signal_type": signal,
                                       "quality": "verified_official", "published_at": iso(published) if published else None,
                                       "metric_observed_at": retrieved if measures else None, "retrieved_at": retrieved,
                                       "limitations": [], "measurements": measures})
    if request_failures and not output["observations"]:
        return dict(output, status=request_failures[0], reason=f"{NAMES[provider]} rejected or did not return this sample.")
    limits = [LIMITATIONS[provider], "Sampled content describes publications and engagement. Search volumes and prior counter values are unavailable. Region and language are not filtered."]
    if hashtag_snapshot:
        limits.append("The Hashtag API omits publication timestamps. These recent results cannot be assigned to the requested or baseline period individually.")
    if request_failures:
        limits.append("A follow-up API request failed; retained evidence from the successful request.")
    observations = output["observations"]
    if provider == "linkedin" and maximum > 1:
        replies = [row for row in observations if row["signal_type"] == "comment"]
        posts = [row for row in observations if row["signal_type"] == "discussion"]
        reply_slots = min(len(replies), max(maximum - len(posts), maximum // 3, 1))
        output["observations"] = posts[:maximum - reply_slots] + replies[:reply_slots]
    else:
        output["observations"] = observations[:maximum]
    return dict(output, status="partial", reason=f"Sampled {NAMES[provider]} content." if output["observations"] else
                f"No eligible {NAMES[provider]} content in the API sample.", actual_window=window(after, before, "UTC", "rolling") if hashtag_snapshot else
                window(after, before, run["timezone"]),
                effective_filters={"topic": topic, "region": None, "language": None},
                limitations=limits, rights={"storage_permitted": True,
                    "basis": f"Operator-confirmed {NAMES[provider]} approval for collection, processing and retention.",
                    "reference": {"x": "https://developer.x.com/en/developer-terms/agreement-and-policy",
                                  "instagram": "https://developers.facebook.com/terms/",
                                  "linkedin": "https://www.linkedin.com/legal/l/api-terms-of-use"}[provider]})


def main():
    parser = SetupParser(description=__doc__)
    parser.add_argument("provider", choices=ROUTES)
    parser.add_argument("command", choices=("setup", "status", "collect"))
    parser.add_argument("--target")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--out")
    parser.add_argument("--days", type=int)
    parser.add_argument("--max-records", type=int, default=20)
    for name in ("start", "end", "timezone", "topic", "hunt-mode"):
        parser.add_argument("--" + name)
    args = parser.parse_args()
    provider = args.provider
    path = Path(os.environ.get("NICHE_HUNTER_CONFIG_DIR", Path.home() / ".config/niche-hunter")) / (provider + ".json")
    try:
        original = read_config(path)
        if original is not None:
            require(path.stat().st_mode & 0o077 == 0, "Social settings must be readable only by their owner")
        settings = json.loads(original) if original else {}
        require(isinstance(settings, dict), "Invalid private social settings")
        if args.command == "setup":
            require(original is None or args.replace, "Use --replace to rotate existing settings.")
            require(sys.stdin.isatty(), "Run setup in your own interactive terminal.")
            approval = " and authorize consumption of API credits" if provider == "x" else ""
            approved = input(f"Do you have approval for this use and retention{approval}? [y/N] ").strip().lower() == "y"
            require(approved, "Confirm approved access before setup.")
            settings = {"approved": approved}
            if provider in {"linkedin", "instagram"}:
                settings["account_id"] = input("Approved numeric account or organization ID: ").strip()
            if provider == "linkedin":
                settings["api_version"] = input("Supported LinkedIn API version (YYYYMM): ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                settings["token"] = getpass.getpass("Access token (hidden): ").strip()
            require(not access_missing(provider, settings), "Check the approved access settings.")
            write_config(path, original, json.dumps(settings) + "\n")
            print("Saved private settings. Authentication has not been tested.")
        elif args.command == "status":
            missing = access_missing(provider, settings)
            print(json.dumps({"provider": provider, "ready": not missing, "missing": missing, "authentication_verified": False}))
        else:
            require(not access_missing(provider, settings) and args.out, "Configure approved access and specify --out before collection.")
            forwarded = ["collect", "--providers", provider, "--out", args.out]
            for name in ("days", "start", "end", "timezone", "topic", "hunt_mode"):
                value = getattr(args, name)
                if value is not None:
                    forwarded += ["--" + name.replace("_", "-"), str(value)]
            run = parameters(research_parser().parse_args(forwarded), datetime.now(UTC))
            output = prepare_output(args.out)
            payload = collect(provider, run, settings, target=args.target, maximum=args.max_records)
            serialized = json.dumps(payload, indent=2, allow_nan=False)
            require(all(secret not in serialized for secret in {settings["token"], quote(settings["token"], safe=""), quote_plus(settings["token"])}),
                    "Provider response contained credential material.")
            with open(output, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
                handle.write(serialized + "\n")
            print(json.dumps({"provider": provider, "status": payload["status"], "external_calls": payload["collection"]["external_calls"]}))
    except (ValueError, KeyError, TypeError, OSError, EOFError, getpass.GetPassWarning):
        parser.exit(2, "Check the provider's approved settings, scope and output path.\n")


if __name__ == "__main__":
    main()
