"""Local Claude Desktop MCP tools for Niche Hunter."""

import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from urllib.parse import quote, quote_plus

import anyio
import certifi
import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.server.stdio import stdio_server
from mcp.types import ToolAnnotations
from referencing import Registry

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/niche-hunter/scripts"))

import research
import broker_evidence
import brokers
import pinterest
import meta_ads
import reddit
import semrush
import social
import tiktok
import youtube
from public_sources import collect_public
from report_pdf import pdf_bytes


ENV_KEYS = {
    "tokconnect": "NICHE_HUNTER_TOKCONNECT_KEY",
    "youtube_api_key": "NICHE_HUNTER_YOUTUBE_KEY",
    "serpapi_api_key": "NICHE_HUNTER_SERPAPI_KEY",
    "meta_token": "NICHE_HUNTER_META_TOKEN",
    "reddit_token": "NICHE_HUNTER_REDDIT_TOKEN",
    "semrush": "NICHE_HUNTER_SEMRUSH_KEY",
    "pinterest": "NICHE_HUNTER_PINTEREST_TOKEN",
    **{name: f"NICHE_HUNTER_{name.upper()}_KEY" for name in ("monid", "treg")},
    **{f"{name}_token": f"NICHE_HUNTER_{name.upper()}_TOKEN" for name in social.ROUTES},
}
PROVIDER_KEY = re.compile(r"[A-Za-z0-9._~+/-]{8,500}=*")
TOKEN_FORMATS = {"meta_token": meta_ads.TOKEN, "reddit_token": reddit.TOKEN, "semrush": semrush.KEY_PATTERN,
                 **{f"{name}_token": social.TOKEN for name in social.ROUTES}}
PROVIDER_QUOTAS = {"tiktok": ("tokconnect_credits",),
                   "youtube": ("serpapi_searches", "youtube_search_calls", "youtube_comment_units")}
MANIFEST = Path(__file__).resolve().with_name("manifest.json")
DESKTOP_MANIFEST = json.loads(MANIFEST.read_text(encoding="utf-8"))
QUOTA_SETTINGS = {name: DESKTOP_MANIFEST["user_config"][f"{name}_per_run"]
                  for names in PROVIDER_QUOTAS.values() for name in names}
QUOTA_DEFAULTS = {name: config["default"] for name, config in QUOTA_SETTINGS.items()}
BROKER_DEFAULTS = {"monid_calls": brokers.DEFAULT_MONID_CALLS, "treg_budget_cents": brokers.DEFAULT_TREG_CENTS,
                   "pinterest_calls": pinterest.DEFAULT_CALLS, "pinterest_search_calls": pinterest.DEFAULT_CALLS,
                   "monid_pinterest_cents": brokers.DEFAULT_MONID_PINTEREST_CENTS}
TOKCONNECT_URL = "https://mcp.tokconnect.com/mcp"
TOKCONNECT_TOOL = "demand_find_topics"
RUN_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def now():
    return datetime.now(research.UTC)


def injected_keys():
    # Keep provider keys out of the process environment after reading them.
    keys = {}
    for name, variable in ENV_KEYS.items():
        value = os.environ.pop(variable, "").strip()
        if TOKEN_FORMATS.get(name, PROVIDER_KEY).fullmatch(value):
            keys[name] = value
    return keys


def injected_social_settings():
    settings = {}
    for provider in social.ROUTES:
        prefix = f"NICHE_HUNTER_{provider.upper()}"
        settings[provider] = {
            "approved": os.environ.pop(f"{prefix}_APPROVED", "").lower() == "true",
            "account_id": os.environ.pop(f"{prefix}_ACCOUNT_ID", "").strip(),
            "api_version": os.environ.pop(f"{prefix}_API_VERSION", "").strip(),
        }
    return settings


def injected_broker_approvals():
    return {
        "monid": {f"{scope}_approved": os.environ.pop(f"NICHE_HUNTER_MONID_{scope.upper()}_APPROVED",
                                                     "").lower() == "true" for scope in brokers.APPROVALS["monid"]},
        "treg": {"treg_approved": os.environ.pop("NICHE_HUNTER_TREG_APPROVED", "").lower() == "true",
                 "pinterest_approved": os.environ.pop("NICHE_HUNTER_TREG_PINTEREST_APPROVED", "").lower() == "true"},
        "pinterest": {"pinterest_approved": os.environ.pop("NICHE_HUNTER_PINTEREST_APPROVED", "").lower() == "true"},
    }


def injected_limits(defaults=QUOTA_DEFAULTS):
    limits = {}
    for name, default in defaults.items():
        value = os.environ.pop(f"NICHE_HUNTER_{name.upper()}_PER_RUN", "").strip()
        if not value:
            limits[name] = default
        else:
            try:
                number = Decimal(value)
                limits[name] = int(number) if number.is_finite() and number >= 0 and number == number.to_integral_value() else 0
            except InvalidOperation:
                limits[name] = 0
    return limits


def plan_calls(providers, imported, limits, imported_attempts=0, trends_csv=False, region=None, *,
               app_id=None, hn_thread=None, reddit_thread=None):
    live = set(providers) - set(imported)
    plan = dict.fromkeys(QUOTA_DEFAULTS, 0)
    plan["imported_attempts"] = imported_attempts
    plan["signals_downloads"] = 2 if "chatgpt" in live else 0
    plan["meta_requests"] = int("meta" in live)
    plan["reddit_requests"] = (1 if reddit_thread else reddit.MAX_ATTEMPTS) if "reddit" in live else 0
    plan.update({name + "_requests": social.ATTEMPTS[name] for name in live if name in social.ROUTES})
    plan.update(research.public_request_plan(live, trends_csv=trends_csv, region=region, extra_attempts=None,
                                             app_id=app_id, hn_thread=hn_thread))
    if "tiktok" in live:
        plan["tokconnect_credits"] = limits["tokconnect_credits"]
    if "youtube" in live:
        for name in PROVIDER_QUOTAS["youtube"]:
            plan[name] = limits[name]
    return plan


def check_size(value):
    data = json.dumps(value, allow_nan=False).encode()
    research.require(len(data) <= research.MAX_BYTES, "Research input exceeds 10 MiB")
    return data


async def collect_tokconnect(key, topic, limit):
    arguments = {"method": "search" if topic else "trending", "limit": min(20, limit)}
    if topic:
        arguments["keyword"] = topic
    capture = {"schema_version": research.VERSION, "external_calls": 0,
               "new_paid_spending_usd": 0, "calls": []}

    async def request():
        headers = {"Authorization": "Bearer " + key}
        async with httpx.AsyncClient(headers=headers, timeout=20, follow_redirects=False,
                                     trust_env=False) as client:
            async with streamable_http_client(TOKCONNECT_URL, http_client=client) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=25)) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    tool = next((item for item in tools if item.name == TOKCONNECT_TOOL), None)
                    if tool is None:
                        capture["status"] = "not_supported"
                        return
                    Draft202012Validator(tool.inputSchema, registry=Registry()).validate(arguments)
                    capture["external_calls"] = 1
                    response = await session.call_tool(TOKCONNECT_TOOL, arguments)
                    body = response.model_dump(mode="json", by_alias=True, exclude_none=True)
                    check_size(body)
                    capture["calls"].append({"tool": TOKCONNECT_TOOL, "arguments": arguments,
                                             "retrieved_at": research.iso(now()), "response": body})

    try:
        await asyncio.wait_for(request(), timeout=35)
    except Exception as error:
        if capture["calls"]:
            return capture
        # MCP/anyio can wrap transport errors in exception groups.
        pending = [error]
        status = "unavailable"
        while pending:
            item = pending.pop()
            pending.extend(getattr(item, "exceptions", ()))
            if isinstance(item, httpx.HTTPStatusError):
                status = tiktok.ERRORS.get(item.response.status_code, "unavailable")
                break
        capture["status"] = status
    return capture


class DesktopResearch:
    def __init__(self, keys, root, limits=None, reddit_user_agent=None, reddit_approved=False, semrush_approved=False,
                 social_settings=None, broker_approvals=None, broker_limits=None):
        self.keys = keys
        self.root = root
        self.extension_version = DESKTOP_MANIFEST["version"]
        self.limits = {name: (limits or {}).get(name, default) for name, default in QUOTA_DEFAULTS.items()}
        self.broker_limits = {name: (broker_limits or {}).get(name, default) for name, default in BROKER_DEFAULTS.items()}
        research.require(all(type(value) is int and value >= 0 for value in (self.limits | self.broker_limits).values()),
                         "Use nonnegative whole numbers for per-run limits")
        self.reddit_user_agent = reddit_user_agent
        self.reddit_approved = reddit_approved
        self.semrush_approved = semrush_approved
        self.social_settings = {name: {**(social_settings or {}).get(name, {}), "token": keys.get(f"{name}_token")}
                                for name in social.ROUTES}
        self.broker_settings = {name: {**(broker_approvals or {}).get(name, {}), "key": keys.get(name)}
                                for name in brokers.SIGNUP}

    def check_content(self, value):
        data = check_size(value)
        for key in self.keys.values():
            if any(candidate.encode() in data for candidate in {key, quote(key, safe=""), quote_plus(key)}):
                raise ValueError("Provider credentials are accepted only through the extension settings")

    def semrush_status(self):
        return semrush.status(self.keys.get("semrush"), self.semrush_approved)

    async def semrush_keyword(self, keyword, country):
        self.check_content([keyword, country])
        return await asyncio.to_thread(semrush.lookup, keyword, country, self.keys.get("semrush"),
                                       self.semrush_approved)

    async def treg_keyword(self, keyword, country, budget):
        self.check_content([keyword, country, budget])
        _, wallet = self.broker_run_limits(treg_budget_usd=budget)
        return await asyncio.to_thread(broker_evidence.keyword_lookup, self.broker_settings, keyword, country,
                                       wallet)

    def broker_run_limits(self, monid_calls=None, treg_budget_usd=None):
        return brokers.run_limits(monid_calls, treg_budget_usd, default_monid=self.broker_limits["monid_calls"],
                                  default_treg_cents=self.broker_limits["treg_budget_cents"])

    def status(self, providers, imported=(), region=None, google_trends_csv_supplied=False, *,
               app_store_app=None, hacker_news_thread=None, reddit_thread=None, topic=None, meta_region=None,
               youtube_trends_csv_supplied=False, treg_budget_usd=None, without_monid=False, social_targets=None,
               limits=None, app_store_region=None, treg_providers=None, monid_calls=None, max_records=20,
               pinterest_calls=None, pinterest_search_calls=None, monid_pinterest_cents=None):
        selected = research.selected_providers(providers)
        research.require(1 <= max_records <= 100, "Use 1 to 100 records per provider")
        app_id, app_region, hn_thread = research.public_targets(
            SimpleNamespace(region=region, app_store_region=app_store_region, app_store_app=app_store_app,
                            hacker_news_thread=hacker_news_thread), selected)
        if reddit_thread is not None:
            research.require("reddit" in selected and "reddit" not in imported, "Use a thread only with live Reddit.")
            reddit.thread_target(reddit_thread)
        limits = self.limits if limits is None else limits
        monid_limit, budget = self.broker_run_limits(monid_calls, treg_budget_usd)
        overrides = {"pinterest_calls": pinterest_calls, "pinterest_search_calls": pinterest_search_calls,
                     "monid_pinterest_cents": monid_pinterest_cents}
        research.require(all(v is None or type(v) is int and v >= 0 for v in overrides.values()),
                         "Use nonnegative whole numbers for Pinterest limits")
        pin_limits = {k: self.broker_limits[k] if v is None else min(self.broker_limits[k], v)
                      for k, v in overrides.items()}
        broker_plan = broker_evidence.plan(self.broker_settings, selected, budget=budget, monid_calls=monid_limit,
                                           without_monid=without_monid, topic=topic, region=region, meta_region=meta_region,
                                           reddit_thread=reddit_thread, social_targets=social_targets,
                                           treg_providers=treg_providers, maximum=max_records, **pin_limits)
        checks = []
        for provider in selected:
            missing = []
            research.require(provider != "pinterest" or provider not in imported, "Use a permitted live Pinterest route.")
            if provider in imported:
                route = "normalized_import"
            elif provider == "chatgpt":
                route = "public_openai_signals"
            elif provider == "google_trends" and google_trends_csv_supplied:
                route = "google_trends_web_csv"
            elif provider in research.PUBLIC_ROUTES:
                route = research.PUBLIC_ROUTES[provider]
            elif provider == "tiktok":
                route = "tokconnect_mcp"
                if "tokconnect" not in self.keys:
                    missing.append("TokConnect API key")
            elif provider == "youtube":
                route = "youtube_data_and_csv" if youtube_trends_csv_supplied else "serpapi_and_youtube_data"
                if "youtube_api_key" not in self.keys:
                    missing.append("YouTube Data API v3 key")
                treg_trends_ready = broker_plan.get("youtube", {}).get("treg", {}).get("ready")
                if not youtube_trends_csv_supplied and ("serpapi_api_key" not in self.keys or not limits["serpapi_searches"]):
                    if treg_trends_ready:
                        route = "treg_trends_and_youtube_data"
                    else:
                        missing.append("SerpApi API key and positive allowance")
            elif provider == "meta":
                route = "meta_ads_archive"
                if "meta_token" not in self.keys:
                    missing.append("Meta Ad Library access token")
                if broker_plan.get("meta", {}).get("treg", {}).get("ready") and (
                        (meta_region or region or "").strip().upper() not in meta_ads.EU_COUNTRIES):
                    missing.append("Supported official Meta archive country")
            elif provider == "pinterest":
                route = "pinterest_trends"
                official = broker_plan[provider]["pinterest"]
                if not official["ready"]:
                    missing.append("Pinterest Trends: " + official["status"].replace("_", " "))
            elif provider in social.ROUTES:
                route = social.ROUTES[provider]
                missing.extend(social.access_missing(provider, self.social_settings[provider]))
            else:
                route = reddit.ROUTE
                missing.extend(reddit.access_missing(self.keys.get("reddit_token"), self.reddit_user_agent,
                                                    self.reddit_approved))
            if provider not in imported:
                missing.extend(name + " per-run limit" for name in PROVIDER_QUOTAS.get(provider, ())
                               if limits[name] == 0 and not (name == "serpapi_searches" and route != "serpapi_and_youtube_data"))
            alternatives = broker_plan.get(provider, {})
            active = [name for name, details in alternatives.items() if details["ready"]]
            checks.append({"provider": provider, "ready": not missing or bool(active),
                           "route": active[0] if missing and active else route,
                           "missing": [] if active else missing, "native_ready": not missing, "native_route": route,
                           **({"broker_routes": alternatives, "native_missing": missing} if alternatives else {})})
        # The unified Pinterest plan already includes the official API attempts.
        native = [row["provider"] for row in checks if row["native_ready"] and row["provider"] != "pinterest"]
        planned = plan_calls(native, imported, limits, region=app_region, trends_csv=google_trends_csv_supplied,
                             app_id=app_id, hn_thread=hn_thread, reddit_thread=reddit_thread)
        if any(row["provider"] == "youtube" and row["native_route"] != "serpapi_and_youtube_data" for row in checks):
            planned["serpapi_searches"] = 0
        return {"ready": all(item["ready"] for item in checks), "providers": checks,
                "optional_checks": {"semrush": self.semrush_status(), "treg_keyword": brokers.readiness(self.broker_settings, "treg")},
                "broker_plan": broker_evidence.plan_summary(broker_plan, budget, monid_limit),
                "broker_owner_limits": dict(self.broker_limits), "broker_limit_defaults": dict(BROKER_DEFAULTS),
                "extension_version": self.extension_version, "owner_limits": dict(self.limits),
                "limit_defaults": dict(QUOTA_DEFAULTS),
                "maximum_planned_attempts": planned,
                "checks": "Configuration and per-run limits only. Provider balances are not checked here.",
                "report_directory": str(self.root)}

    async def collect(self, providers, days, start, end, timezone, topic, region, language,
                      free_tokconnect_credits, free_serpapi_searches, youtube_search_calls,
                      youtube_comment_units, max_records, imports, youtube_seed=None, google_trends_csv=None,
                      app_store_region=None, app_store_topic=None, google_trends_region=None, hunt_mode="product_hunt",
                      meta_region=None, reddit_community=None, reddit_thread=None, social_targets=None,
                      youtube_transcripts=None, app_store_app=None, hacker_news_thread=None, youtube_trends_csv=None,
                      treg_budget_usd=None, without_monid=False, treg_providers=None, monid_calls=None,
                      pinterest_calls=None, pinterest_search_calls=None, monid_pinterest_cents=None):
        self.check_content([providers, start, end, timezone, topic, region, language, imports, youtube_seed,
                            google_trends_csv, app_store_region, app_store_topic, google_trends_region, hunt_mode,
                            meta_region, reddit_community, reddit_thread, social_targets, youtube_transcripts,
                            app_store_app, hacker_news_thread, youtube_trends_csv, treg_budget_usd, treg_providers])
        research.require(1 <= max_records <= 100, "Use 1 to 100 records per provider")
        research.require(topic is None or 0 < len(topic.strip()) <= 100, "Use a topic of at most 100 characters")
        args = SimpleNamespace(providers=providers, exclude_providers=None, days=days, start=start, end=end,
                               timezone=timezone, topic=topic, region=region, language=language,
                               max_records=max_records, request=None, offline=False, signals_file=None,
                               app_store_region=app_store_region, app_store_topic=app_store_topic,
                               google_trends_region=google_trends_region, hunt_mode=hunt_mode, meta_region=meta_region,
                               app_store_app=app_store_app, hacker_news_thread=hacker_news_thread)
        run = research.parameters(args, now())
        if "meta" not in run["providers"]:
            research.require(meta_region is None, "Use meta_region only with the Meta provider")
        research.require(google_trends_csv is None or "google_trends" in run["providers"],
                         "Use google_trends_csv only with the Google Trends provider")
        sources = {}
        for payload in imports:
            provider = payload.get("provider")
            research.require(provider in run["providers"] and provider not in sources,
                             "Supply at most one import per selected provider")
            source = research.collect_import(payload, run, max_records, max_external_calls=None)
            research.require(source["status"] in {"ok", "partial"},
                             "Supply a usable import matching the requested topic")
            sources[provider] = source
        if youtube_transcripts is not None:
            research.require("youtube" in sources, "Use transcript excerpts with a normalized YouTube import.")
            youtube.add_transcript_context(sources["youtube"], youtube_transcripts)
        if youtube_trends_csv is not None:
            research.require("youtube" in run["providers"] and "youtube" not in sources,
                             "Use YouTube Trends CSV only with the live YouTube provider.")
            youtube_trends_csv = youtube.inline_trends_manifest(youtube_trends_csv)
            youtube.validate_trends_manifest(youtube_trends_csv, run, now())
        overrides = {"tokconnect_credits": free_tokconnect_credits, "serpapi_searches": free_serpapi_searches,
                     "youtube_search_calls": youtube_search_calls, "youtube_comment_units": youtube_comment_units}
        research.require(all(value is None or type(value) is int and value >= 0 for value in overrides.values()),
                         "Use a nonnegative whole number for an explicit per-run override")
        available = {name: limit if overrides[name] is None else min(limit, overrides[name])
                     for name, limit in self.limits.items()}
        app_region = run["public_scope"].get("app_store", {}).get("region")
        status = self.status(providers, sources, run["region"], google_trends_csv is not None,
                             app_store_app=run.get("app_store_app_id"), hacker_news_thread=run.get("hacker_news_thread"),
                             reddit_thread=reddit_thread, topic=run["topic"], meta_region=run.get("meta_region"),
                             youtube_trends_csv_supplied=youtube_trends_csv is not None, treg_budget_usd=treg_budget_usd,
                             without_monid=without_monid, social_targets=social_targets, limits=available,
                             app_store_region=app_region, treg_providers=treg_providers, monid_calls=monid_calls,
                             max_records=max_records, pinterest_calls=pinterest_calls,
                             pinterest_search_calls=pinterest_search_calls, monid_pinterest_cents=monid_pinterest_cents)
        if "youtube" in run["providers"] and "youtube" not in sources and youtube_trends_csv is None:
            youtube_state = next(item for item in status["providers"] if item["provider"] == "youtube")
            if not any(route["ready"] for route in youtube_state.get("broker_routes", {}).values()):
                research.require(all(overrides[name] != 0 for name in PROVIDER_QUOTAS["youtube"]),
                                 "Use a YouTube import or exclude YouTube when one of its limits is zero")
        if not status["ready"]:
            return {"error": "Configure every selected provider before collection.", **status}

        native = {item["provider"]: item["native_route"] for item in status["providers"]
                  if item["native_ready"] and item["provider"] != "pinterest" and item["provider"] not in sources}
        broker_plan = {item["provider"]: item["broker_routes"] for item in status["providers"] if "broker_routes" in item}
        live_tiktok, live_youtube, live_reddit = ("tiktok" in native, "youtube" in native, "reddit" in native)
        broker_community = reddit_community
        research.require((reddit_community is None and reddit_thread is None) or ("reddit" in run["providers"] and "reddit" not in sources),
                         "Use a community or thread only with live Reddit.")
        if live_reddit:
            research.require(not (reddit_thread and reddit_community), "Use either a Reddit community or a thread.")
            if reddit_thread is None:
                reddit_community = reddit.scope(run["topic"], reddit_community)
        live_social = native.keys() & social.ROUTES.keys()
        social_targets = social_targets or {}
        research.require(social_targets.keys() <= live_social, "Use social targets only for selected live social providers.")
        for provider in run["providers"]:
            if provider in live_social:
                social.scope(provider, run["topic"], social_targets.get(provider))
        imported_attempts = sum(source["usage"]["external_calls"] for source in sources.values())
        planned = plan_calls(native, sources, available, imported_attempts,
                             trends_csv=google_trends_csv is not None, region=app_region,
                             app_id=run.get("app_store_app_id"), hn_thread=run.get("hacker_news_thread"),
                             reddit_thread=reddit_thread)
        if live_youtube and native["youtube"] != "serpapi_and_youtube_data":
            planned["serpapi_searches"] = 0
        _, broker_budget = self.broker_run_limits(monid_calls, treg_budget_usd)
        broker_limits = status["broker_plan"]
        run["limits"]["max_external_calls"] = sum(planned.values()) + broker_limits["maximum_attempts"]
        run["limits"]["new_paid_spending_usd"] = broker_budget / 1_000_000 if broker_limits["planned_treg_calls"] else 0
        run["limits"]["new_paid_spending_usd"] += float(broker_limits["monid_pinterest_budget_usd"])
        run["limits"]["max_helper_http_attempts"] = broker_limits["maximum_attempts"]
        run["limits"]["max_helper_http_attempts"] += planned["signals_downloads"] + sum(
            planned.get(provider + "_requests", 0) for provider in research.PUBLIC_ROUTES)
        if youtube_seed is not None:
            research.require("youtube" in run["providers"] and not run["topic"], "Use youtube_seed only with YouTube and no topic")
            youtube_seed = youtube_seed.strip()
            research.require(0 < len(youtube_seed) <= 100 and "," not in youtube_seed,
                             "Use a single YouTube Trends seed of at most 100 characters")
        if live_youtube:
            research.require(planned["youtube_comment_units"] >= 1,
                             "Leave at least three attempts for YouTube Trends, videos and comments")
            youtube_calls = sum(planned[name] for name in PROVIDER_QUOTAS["youtube"])
            research.require(not run["topic"] or "," not in run["topic"], "Use a single YouTube Trends term")
            youtube.trends_window(run["requested_window"], now())

        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        out = self.root / run["id"]
        out.mkdir(mode=0o700)
        actual = dict.fromkeys(planned, 0)
        actual["imported_attempts"] = imported_attempts
        broker_run = brokers.BrokerRun(self.broker_settings, broker_budget)
        for provider in run["providers"]:
            extra, trends_scopes = await asyncio.to_thread(
                broker_evidence.collect_provider, broker_run, provider, broker_plan, run, max_records,
                community=broker_community, youtube_seed=youtube_seed)
            self.check_content(extra)
            if provider not in native:
                sources[provider] = broker_evidence.merge_sources(sources.get(provider), extra, max_records)
                continue
            source = research.source_result(provider, run, native[provider])
            try:
                if provider == "chatgpt":
                    source = await asyncio.to_thread(research.collect_signals, run, args, out, source,
                                                     planned["signals_downloads"])
                elif provider in research.PUBLIC_ROUTES:
                    source = await asyncio.to_thread(collect_public, run, source, google_trends_csv,
                                                     attempts=planned[provider + "_requests"])
                    actual[provider + "_requests"] = source["usage"]["helper_http_attempts"]
                elif provider == "reddit":
                    payload = await asyncio.to_thread(reddit.collect, run, self.keys["reddit_token"],
                                                      self.reddit_user_agent, self.reddit_approved,
                                                      community=reddit_community, thread=reddit_thread, maximum=max_records,
                                                      attempts=planned["reddit_requests"])
                    actual["reddit_requests"] = source["usage"]["external_calls"] = payload["collection"]["external_calls"]
                    self.check_content(payload)
                    run["generated_at"] = research.iso(now())
                    source = research.collect_import(payload, run, max_records, source, max_external_calls=None)
                    source["provenance"]["mode"] = "live_desktop_collection"
                elif provider in social.ROUTES:
                    payload = await asyncio.to_thread(social.collect, provider, run, self.social_settings[provider],
                                                      target=social_targets.get(provider), maximum=max_records)
                    actual[provider + "_requests"] = source["usage"]["external_calls"] = payload["collection"]["external_calls"]
                    self.check_content(payload)
                    run["generated_at"] = research.iso(now())
                    source = research.collect_import(payload, run, max_records, source, max_external_calls=None)
                    source["provenance"]["mode"] = "live_desktop_collection"
                elif provider == "meta":
                    payload = await asyncio.to_thread(meta_ads.collect, run, self.keys["meta_token"],
                                                      region=run["meta_region"], maximum=max_records)
                    actual["meta_requests"] = source["usage"]["external_calls"] = payload["collection"]["external_calls"]
                    self.check_content(payload)
                    run["generated_at"] = research.iso(now())
                    source = research.collect_import(payload, run, max_records, source, max_external_calls=None)
                    source["provenance"]["mode"] = "live_desktop_collection"
                elif provider == "tiktok":
                    capture = await collect_tokconnect(self.keys["tokconnect"], run["topic"], max_records)
                    source["usage"]["external_calls"] = capture["external_calls"]
                    actual["tokconnect_credits"] = capture["external_calls"]
                    self.check_content(capture)
                    payload = tiktok.normalize(capture, desktop_credit_limit=planned["tokconnect_credits"])
                    run["generated_at"] = research.iso(now())
                    source = research.collect_import(payload, {**run, "topic": None}, max_records, source,
                                                     max_external_calls=None)
                    source["provenance"]["mode"] = "live_desktop_collection"
                    if run["topic"] and source["observations"]:
                        source["topic_review_pending"] = True
                    if source["status"] == "auth_required":
                        source["reason"] = "TokConnect rejected the extension key. Check it in Claude Desktop settings."
                elif provider == "youtube":
                    trends_input = youtube_trends_csv
                    if native["youtube"] == "treg_trends_and_youtube_data":
                        research.require(trends_scopes, "Treg did not supply a valid YouTube Trends scope.")
                        trends_input = {"property": "youtube", "scopes": trends_scopes}
                    options = SimpleNamespace(max_calls=youtube_calls, max_queries=planned["youtube_search_calls"],
                                              max_videos=min(max_records, planned["youtube_comment_units"]),
                                              free_trends_calls=planned["serpapi_searches"],
                                              max_trends_calls=planned["serpapi_searches"],
                                              trends_file=None, seed=[youtube_seed] if youtube_seed else None,
                                              select_query=None, pages_per_video=planned["youtube_comment_units"])
                    network = youtube.Network(self.keys, youtube_calls, planned["serpapi_searches"],
                                              method_limits={"related_queries": planned["serpapi_searches"],
                                                             "search": planned["youtube_search_calls"],
                                                             "comment": planned["youtube_comment_units"]})
                    try:
                        supplemental = {"trends_manifest": trends_input} if trends_input is not None else {}
                        capture = await asyncio.to_thread(youtube.collect_capture, run, options, self.keys, network,
                                                          **supplemental)
                    finally:
                        source["usage"]["external_calls"] = network.used
                        actual["serpapi_searches"] = sum(call["service"] == "serpapi" for call in network.calls)
                        actual["youtube_search_calls"] = sum(call["method"] == "search" for call in network.calls)
                        actual["youtube_comment_units"] = network.used - actual["serpapi_searches"] - actual["youtube_search_calls"]
                    self.check_content(capture)
                    capture["collection"].pop("free_trends_calls_confirmed", None)
                    payload = youtube.normalize(capture, maximum=max_records, max_external_calls=youtube_calls)
                    run["generated_at"] = research.iso(now())
                    source = research.collect_import(payload, run, max_records, source, max_external_calls=None)
                    source["provenance"]["mode"] = "live_desktop_collection"
                self.check_content(source)
            except Exception:
                failed = research.source_result(provider, run, source.get("adapter"))
                failed.update(status="unavailable", usage=source["usage"],
                              reason="Provider connection, response or local processing failed; inspect access and coverage.")
                source = failed
            sources[provider] = broker_evidence.merge_sources(source, extra, max_records)

        if "chatgpt" in sources:
            actual["signals_downloads"] = sources["chatgpt"]["usage"]["helper_http_attempts"]
        run["extension_version"] = self.extension_version
        run["desktop_budget"] = {"planned_attempts": planned, "actual_attempts": actual}
        if broker_plan:
            run["broker_usage"] = broker_evidence.usage_summary(broker_run, broker_limits)
        if live_tiktok or live_youtube:
            run["desktop_budget"]["limit_source"] = "extension_settings"
            run["desktop_budget"]["requested_overrides"] = {name: value for name, value in overrides.items()
                                                               if value is not None}
        result = {"schema_version": research.VERSION, "run": run,
                  "catalog": {"version": research.CATALOG["version"],
                              "categories": [item["id"] for item in research.CATALOG["categories"]],
                              "scope": research.CATALOG["scope"]},
                  "sources": [sources[provider] for provider in run["providers"]],
                  "analysis": {"status": "pending", "findings": [], "hypotheses": [],
                               "gaps": ["Calling-agent analysis pending."]}}
        self.check_content(result)
        with (out / "results.json").open("x", encoding="utf-8") as pending:
            json.dump(result, pending, ensure_ascii=False, indent=2, allow_nan=False)
        return result

    def finalize(self, run_id, analysis, tiktok_evidence_ids):
        self.check_content([run_id, analysis, tiktok_evidence_ids])
        research.require(RUN_ID.fullmatch(run_id), "Use a run ID returned by niche_hunter_collect")
        out = self.root / run_id
        result_path = out / "results.json"
        research.require(not out.is_symlink() and not result_path.is_symlink(), "Invalid run directory")
        result = research.load_json(result_path)
        research.require(result["run"]["id"] == run_id, "Run ID does not match the stored result")
        for source in result["sources"]:
            if not source.pop("topic_review_pending", False):
                continue
            known = {row["id"] for row in source["observations"] if not row.get("evidence_routes")
                     or any(route["adapter"] == "tokconnect_mcp_search_v1" for route in row["evidence_routes"])}
            research.require(tiktok_evidence_ids is not None and set(tiktok_evidence_ids) <= known,
                             "Supply only reviewed TikTok evidence IDs, or an empty list")
            selected = set(tiktok_evidence_ids)
            source["observations"] = [row for row in source["observations"] if row["id"] in selected or row["id"] not in known]
            topic = result["run"]["topic"]
            source["effective_filters"]["topic"] = topic
            for row in source["observations"]:
                row["topic_terms"] = [topic]
            source["counts"]["accepted"] = len(source["observations"])
            collection = source["provenance"]["collection"]
            for call in collection["calls"]:
                call["retained"] = len(selected)
            kept = {row["source_id"] for row in source["observations"]}
            collection["supplier_trend_readings"] = [row for row in collection["supplier_trend_readings"]
                                                      if row["source_id"] in kept]
            if not source["observations"]:
                source["reason"] = "No sampled TikTok candidates passed topical review."
        result["analysis"] = research.validate_analysis(analysis, result)
        document = research.build_report(result)
        pdf = pdf_bytes(document)
        for name in ("report.md.tmp", "report.pdf.tmp", "results.json.tmp"):
            research.require(not (out / name).exists() and not (out / name).is_symlink(), "Run has a staged output")
        research.save_run(out, result, pdf)
        return {"directory": str(out), "files": {name: str(out / name)
                for name in ("report.md", "report.pdf", "results.json")},
                "markdown": (out / "report.md").read_text(encoding="utf-8")}


def make_server(desktop):
    server = FastMCP("Niche Hunter Desktop", log_level="ERROR")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def niche_hunter_status(providers: str = ",".join(research.DEFAULT_PROVIDERS),
                            imported_providers: list[str] | None = None, region: str | None = None,
                            app_store_region: str | None = None, google_trends_csv_supplied: bool = False,
                            app_store_app: str | None = None, hacker_news_thread: str | None = None,
                            reddit_thread: str | None = None, topic: str | None = None,
                            meta_region: str | None = None, youtube_trends_csv_supplied: bool = False,
                            treg_budget_usd: str | None = None, without_monid: bool = False,
                            social_targets: dict[str, str] | None = None,
                            treg_providers: list[str] | None = None, monid_calls: int | None = None,
                            max_records: int = 20, pinterest_calls: int | None = None,
                            pinterest_search_calls: int | None = None, monid_pinterest_cents: int | None = None) -> dict[str, Any]:
        """Check selected provider configuration without making network requests. List only imports already available."""
        try:
            desktop.check_content([providers, imported_providers, region, app_store_region,
                                   app_store_app, hacker_news_thread, reddit_thread, topic, meta_region, treg_budget_usd,
                                   social_targets, treg_providers])
            return desktop.status(providers, imported_providers or [], region, google_trends_csv_supplied,
                                  app_store_app=app_store_app, hacker_news_thread=hacker_news_thread, reddit_thread=reddit_thread,
                                  topic=topic, meta_region=meta_region, youtube_trends_csv_supplied=youtube_trends_csv_supplied,
                                  treg_budget_usd=treg_budget_usd, without_monid=without_monid, social_targets=social_targets,
                                  app_store_region=app_store_region, treg_providers=treg_providers,
                                  monid_calls=monid_calls, max_records=max_records, pinterest_calls=pinterest_calls,
                                  pinterest_search_calls=pinterest_search_calls, monid_pinterest_cents=monid_pinterest_cents)
        except ValueError as error:
            message = str(error)
            return {"error": message if message.startswith(("Use ", "Provider credentials ")) else
                    "Use a comma-separated list of implemented providers and valid public targets."}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    async def niche_hunter_collect(providers: str = ",".join(research.DEFAULT_PROVIDERS), days: int | None = None,
                                   start: str | None = None, end: str | None = None, timezone: str | None = None,
                                   topic: str | None = None, region: str | None = None, language: str | None = None,
                                   free_tokconnect_credits: int | None = None, free_serpapi_searches: int | None = None,
                                   youtube_search_calls: int | None = None, youtube_comment_units: int | None = None,
                                   max_records: int = 20,
                                   imports: list[dict] | None = None, youtube_seed: str | None = None,
                                   google_trends_csv: dict | None = None, app_store_region: str | None = None,
                                   app_store_topic: str | None = None, google_trends_region: str | None = None,
                                   hunt_mode: Literal["product_hunt", "trend_hunt"] = "product_hunt",
                                   meta_region: str | None = None,
                                   reddit_community: str | None = None, reddit_thread: str | None = None,
                                   social_targets: dict[str, str] | None = None,
                                   youtube_transcripts: dict | None = None,
                                   app_store_app: str | None = None,
                                   hacker_news_thread: str | None = None, youtube_trends_csv: dict | None = None,
                                   treg_budget_usd: str | None = None, without_monid: bool = False,
                                   treg_providers: list[str] | None = None, monid_calls: int | None = None,
                                   pinterest_calls: int | None = None, pinterest_search_calls: int | None = None,
                                   monid_pinterest_cents: int | None = None) -> dict[str, Any]:
        """Collect after preflight. Omit limit arguments to use the saved defaults."""
        try:
            return await desktop.collect(providers, days, start, end, timezone, topic, region, language,
                                         free_tokconnect_credits, free_serpapi_searches, youtube_search_calls, youtube_comment_units,
                                         max_records, imports or [], youtube_seed, google_trends_csv,
                                         app_store_region, app_store_topic, google_trends_region, hunt_mode,
                                         meta_region, reddit_community, reddit_thread, social_targets, youtube_transcripts,
                                         app_store_app, hacker_news_thread, youtube_trends_csv, treg_budget_usd, without_monid,
                                         treg_providers, monid_calls, pinterest_calls, pinterest_search_calls, monid_pinterest_cents)
        except (ValueError, KeyError, TypeError, OSError) as error:
            message = str(error) if isinstance(error, ValueError) else ""
            if not message.startswith(("Use ", "Confirm ", "Leave ", "The selected ", "Supply ",
                                       "Provider credentials ", "Research input ")):
                message = "Check the dates, time zone, provider inputs and output directory."
            return {"error": message}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True))
    async def niche_hunter_semrush_keyword(keyword: str, country: str) -> dict[str, Any]:
        """After confirming scope and units with the caller, check one keyword in one market for the chat addendum."""
        try:
            return await desktop.semrush_keyword(keyword, country)
        except ValueError as error:
            return {"status": "not_supported", "external_calls": 0, "reason": str(error)}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    async def niche_hunter_treg_keyword(keyword: str, country: str, treg_budget_usd: str | None = None) -> dict[str, Any]:
        """Check one keyword with SE Ranking via approved Treg access, using the saved wallet limit by default."""
        try:
            return await desktop.treg_keyword(keyword, country, treg_budget_usd)
        except ValueError as error:
            return {"status": "not_supported", "reason": str(error)}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def niche_hunter_finalize(run_id: str, analysis: dict,
                              tiktok_evidence_ids: list[str] | None = None) -> dict[str, Any]:
        """Write Markdown and PDF from analysis. For a pending TikTok topic review, pass only relevant evidence IDs."""
        try:
            return desktop.finalize(run_id, analysis, tiktok_evidence_ids)
        except (ValueError, KeyError, TypeError, OSError) as error:
            message = str(error) if isinstance(error, ValueError) else ""
            if not message.startswith(("Use a run ID", "Supply only reviewed ", "Analysis contains ",
                                       "PDF font ", "Provider credentials ")):
                message = "Check the run ID, analysis schema, and local output directory."
            return {"error": message}

    return server


async def run_stdio(server):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    # Pass the original streams so the transport cannot close their shared buffers.
    async with stdio_server(stdin=anyio.wrap_file(sys.stdin), stdout=anyio.wrap_file(sys.stdout)) as (read, write):
        protocol = server._mcp_server
        await protocol.run(read, write, protocol.create_initialization_options())


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    desktop = DesktopResearch(injected_keys(), Path.home() / "Niche Hunter Reports", injected_limits(),
                              reddit_user_agent=os.environ.pop("NICHE_HUNTER_REDDIT_USER_AGENT", "").strip(),
                              reddit_approved=os.environ.pop("NICHE_HUNTER_REDDIT_APPROVED", "").lower() == "true",
                              semrush_approved=os.environ.pop("NICHE_HUNTER_SEMRUSH_APPROVED", "").lower() == "true",
                              social_settings=injected_social_settings(), broker_approvals=injected_broker_approvals(),
                              broker_limits=injected_limits(BROKER_DEFAULTS))
    anyio.run(run_stdio, make_server(desktop))
