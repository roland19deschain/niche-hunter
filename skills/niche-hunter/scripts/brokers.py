#!/usr/bin/env python3
"""Private Pinterest, Monid and Treg configuration and bounded read-only requests."""

import getpass
import json
import os
import re
import sys
import time
import warnings
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, quote_plus, urlencode
from urllib.request import ProxyHandler, Request, build_opener

from public_sources import NoRedirect
from research import MAX_BYTES, UTC, iso, require
from setup_access import SetupError, SetupParser, read_config, write_config

KEY = re.compile(r"[A-Za-z0-9._~+/-]{8,500}={0,2}")
SIGNUP = {"pinterest": "https://developers.pinterest.com/apps/",
          "monid": "https://app.monid.ai/", "treg": "https://treg.to/"}
TERMS = {"pinterest": "https://policy.pinterest.com/en/developer-guidelines",
         "monid": "https://monid.ai/legal/terms", "treg": "https://treg.to/terms"}
APPROVALS = {"pinterest": ("pinterest",), "monid": ("reddit", "youtube", "pinterest"), "treg": ("treg", "pinterest")}
MONID_ROUTES = {
    "tiktok": {"search", "comments"},
    "reddit": {"search", "subreddit-posts", "comments"},
    "youtube": {"search", "comments"},
}
MONID_DAILY_CALLS = 200
TREG_DAILY_CAP_CENTS = 500
DEFAULT_MONID_CALLS = (MONID_DAILY_CALLS + 9) // 10
DEFAULT_TREG_CENTS = (TREG_DAILY_CAP_CENTS + 9) // 10
MICRO_USD_PER_CENT = 10_000
DEFAULT_TREG_BUDGET = DEFAULT_TREG_CENTS * MICRO_USD_PER_CENT
DEFAULT_MONID_PINTEREST_CENTS = 1
MONID_PINTEREST = {"provider": "scrapecreators", "endpoint": "/pinterest/search"}
MONID_PIN_CEILING = 2000
MONID_SCHEMA_CHECKS = 2
MONID_POLL_ATTEMPTS = 2
# Reserve conservative per-call upper amounts (USD millionths), never the displayed starting price.
TREG_ENDPOINTS = {
    "pinterest": ("scrapecreators.v1-pinterest-search", "GET", 2000),
    "csi": ("tikhub.x.tiktok-app-v3-fetch-creator-search-insights", "GET", 1500),
    "suggest": ("tikhub.x.tiktok-web-fetch-search-keyword-suggest", "GET", 1500),
    "x": ("getxapi.x.search.posts", "GET", 500),
    "x_trending": ("getxapi.x.trending.topics", "GET", 500),
    "instagram": ("anyapi.instagram.search.reels", "POST", 3000),
    # HarvestAPI's alternate catalog route is not used. AnyAPI documents variable upstream charges.
    "linkedin": ("anyapi.linkedin.search.posts", "POST", 20000),
    "meta": ("adyntel.meta-ads.library.search", "POST", 14000),
    "trends": ("serpapi.x.google-trends", "GET", 18000),
    "seo": ("seranking.google.keywords.volume", "POST", 2500),
}
TREG_ROUTES = {"pinterest": "pinterest", "tiktok": "csi", "x": "x", "instagram": "instagram", "linkedin": "linkedin",
               "meta": "meta", "google_trends": "trends", "youtube": "trends"}
TREG_PAGINATED = {"pinterest", "x", "instagram", "linkedin", "meta"}


def usd_micro(value):
    try:
        require(isinstance(value, str) and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6})?", value),
                "Use a decimal USD budget with at most six fractional digits.")
        return int(Decimal(value) * 1_000_000)
    except InvalidOperation:
        raise ValueError("Use a decimal USD budget.") from None


def usd(micro):
    return f"{Decimal(micro) / 1_000_000:f}"


def run_limits(monid_calls=None, treg_budget_usd=None, *, default_monid=DEFAULT_MONID_CALLS,
               default_treg_cents=DEFAULT_TREG_CENTS):
    calls = default_monid if monid_calls is None else monid_calls
    require(type(calls) is int and calls >= 0, "Use a nonnegative whole number for Monid data calls.")
    budget = default_treg_cents * MICRO_USD_PER_CENT if treg_budget_usd is None else usd_micro(treg_budget_usd)
    return calls, budget


def config_path(broker):
    return Path(os.environ.get("NICHE_HUNTER_CONFIG_DIR", Path.home() / ".config/niche-hunter")) / f"{broker}.json"


def settings(selected=None):
    saved = {}
    for broker in SIGNUP:
        if selected is not None and broker not in selected:
            continue
        path = config_path(broker)
        raw = read_config(path)
        if raw is not None:
            require(path.stat().st_mode & 0o077 == 0, f"Use owner-only permissions for {broker} settings.")
            value = json.loads(raw)
            require(isinstance(value, dict), f"Use the {broker} setup command to repair private settings.")
            saved[broker] = value
    return saved


def readiness(config, broker, provider=None):
    saved = config.get(broker, {})
    key = saved.get("key")
    configured = isinstance(key, str) and bool(KEY.fullmatch(key))
    scope = "treg" if broker == "treg" else provider
    approved = scope not in APPROVALS[broker] or saved.get(f"{scope}_approved") is True
    if provider == "pinterest":
        approved = approved and saved.get("pinterest_approved") is True
    return {"ready": configured and approved, "key_configured": configured, "use_approved": approved,
            "signup": SIGNUP[broker]}


def secret_forms(config):
    keys = [saved["key"] for saved in config.values() if isinstance(saved.get("key"), str) and saved["key"]]
    return {variant for key in keys for variant in (key, quote(key, safe=""), quote_plus(key))}


def check_private_arguments(config, value):
    serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
    require(not any(secret in serialized for secret in secret_forms(config)),
            "Use private settings for provider credentials.")


def fetch(request):
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
        data = response.read(MAX_BYTES + 1)
        require(len(data) <= MAX_BYTES, "Broker response exceeded the size cap")
        return response.status, response.headers, json.loads(data) if data else None


def http_status(code):
    return {401: "auth_required", 402: "rate_limited", 403: "not_supported", 429: "rate_limited"}.get(code, "unavailable")


class BrokerRun:
    def __init__(self, config, budget=0, transport=None, clock=None):
        self.config = config
        self.transport = transport or fetch
        self.clock = clock or (lambda: datetime.now(UTC))
        self.remaining = budget
        self.blocked = set()
        self.calls = []

    def request(self, broker, path, *, query=None, body=None, cap=None):
        if broker in self.blocked:
            return None, "rate_limited"
        key = self.config[broker]["key"]
        secrets = secret_forms(self.config)
        headers = {"Accept": "application/json", "User-Agent": "Niche-Hunter"}
        if broker == "pinterest":
            require(path.startswith("/v5/trends/keywords/") and body is None, "Use read-only Pinterest Trends.")
            host = "https://api.pinterest.com"
            headers["Authorization"] = "Bearer " + key
        elif broker == "monid":
            host = "https://api.monid.ai"
            headers["Authorization"] = "Bearer " + key
        else:
            require(broker == "treg", "Unknown service")
            host = "https://treg.to"
            headers.update({"X-Treg-Token": key, "X-Treg-Route-Waterfall": "0", "X-Treg-Route-Max-Cost": usd(cap)})
        url = host + path + ("?" + urlencode(query) if query else "")
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        require(not any(secret in url or (data is not None and secret.encode() in data) for secret in secrets),
                "Use private settings for provider credentials.")
        operation = "/v1/runs/status" if broker == "monid" and path.startswith("/v1/runs/") else path
        receipt = {"broker": broker, "operation": operation, "status": "unavailable", "retrieved_at": iso(self.clock())}
        self.calls.append(receipt)
        if cap is not None:
            receipt["cap_micro_usd"] = cap
            receipt["charged_micro_usd"] = None
        try:
            code, reply_headers, payload = self.transport(Request(url, data=data, headers=headers))
        except HTTPError as error:
            code, reply_headers, payload = error.code, error.headers, None
            error.close()
        except (OSError, ValueError, UnicodeError):
            code, reply_headers, payload = 0, {}, None
        status = "ok" if code in {200, 204} or (broker == "monid" and code == 202) else http_status(code)
        receipt["retrieved_at"] = iso(self.clock())
        if cap is not None:
            charged = (reply_headers or {}).get("X-Treg-Cost-Micro", "")
            if isinstance(charged, str) and re.fullmatch(r"[0-9]{1,12}", charged):
                receipt["charged_micro_usd"] = int(charged)
                self.remaining -= int(charged)
            if receipt["charged_micro_usd"] is None or receipt["charged_micro_usd"] > cap:
                self.blocked.add(broker)
                status = "unavailable" if status == "ok" else status
        if status in {"auth_required", "rate_limited"}:
            self.blocked.add(broker)
        if payload is not None:
            try:
                if any(secret in json.dumps(payload, ensure_ascii=False, allow_nan=False) for secret in secrets):
                    status, payload = "unavailable", None
            except (TypeError, ValueError):
                status, payload = "unavailable", None
        receipt["status"] = status
        return (payload if status == "ok" else None), status

    def monid_call(self, operation, provider, action, inputs=None, *, attempts_left=1):
        require(operation in {"inspect", "run"}, "Unknown Monid operation")
        require(action in MONID_ROUTES.get(provider, ()), "Unknown free Monid route")
        if attempts_left <= 0:
            return None, "rate_limited"
        endpoint = f"/free/{provider}/{action}"
        data = {"provider": "sft", "endpoint": endpoint}
        if inputs is not None:
            data["input"] = inputs
        before = len(self.calls)
        payload, status = self.request("monid", "/v1/" + operation, body=data)
        if len(self.calls) > before:
            self.calls[-1]["endpoint"] = endpoint
        if status != "ok":
            return None, status
        def verify(reply):
            if not isinstance(reply, dict) or reply.get("endpoint") != endpoint or reply.get("provider") != "sft":
                return "unavailable"
            price = reply.get("price")
            if (not isinstance(price, dict) or type(price.get("amount")) not in (int, float)
                    or price["amount"] != 0 or price.get("flatFee") not in (None, 0) or price.get("currency") != "USD"):
                self.blocked.add("monid")
                return "not_supported"
            return "ok"

        checked = verify(payload)
        if checked != "ok":
            return None, checked
        if operation == "inspect":
            return payload.get("inputSchema"), "ok"
        for _ in range(min(MONID_POLL_ATTEMPTS, attempts_left - 1)):
            if payload.get("status") not in {"RUNNING", "QUEUED", "PENDING"}:
                break
            run_id = payload.get("runId")
            if not isinstance(run_id, str) or not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", run_id):
                return None, "unavailable"
            time.sleep(1)
            payload, status = self.request("monid", "/v1/runs/" + run_id)
            self.calls[-1]["endpoint"] = endpoint
            checked = verify(payload) if status == "ok" else status
            if checked != "ok":
                return None, checked
        response = payload.get("providerResponse")
        if payload.get("status") != "COMPLETED" or not isinstance(response, dict):
            return None, "unavailable"
        billing = payload.get("billing")
        if isinstance(billing, dict) and any(
                isinstance(cost, dict) and type(cost.get("value")) in (int, float) and cost["value"] > 0
                for cost in (billing.get("actualCost"), billing.get("calculatedCost"), billing.get("reportedCost"))):
            self.blocked.add("monid")
            return None, "not_supported"
        if response.get("httpStatus") in {200, 204, 404}:
            return [] if response["httpStatus"] != 200 else payload.get("output"), "ok"
        status = http_status(response.get("httpStatus"))
        if status in {"auth_required", "rate_limited"}:
            self.blocked.add("monid")
        return None, status

    def pin_search_schema(self):
        reply, status = self.request("monid", "/v1/inspect", body=MONID_PINTEREST)
        if status != "ok":
            return None, status
        if not isinstance(reply, dict) or any(reply.get(k) != v for k, v in MONID_PINTEREST.items()):
            return None, "unavailable"
        price = reply.get("price")
        if (not isinstance(price, dict) or price.get("type") != "PER_CALL" or price.get("currency") != "USD"
                or type(price.get("amount")) not in (int, float) or price.get("flatFee") not in (None, 0)
                or not 0 <= price["amount"] <= MONID_PIN_CEILING / 1_000_000):
            return None, "not_supported"
        return reply.get("inputSchema"), "ok"

    def monid_pin_search(self, inputs):
        """One approved paid search. No retries or switch to another endpoint."""
        if "monid" in self.blocked:
            return None, "rate_limited"
        payload, status = self.request("monid", "/v1/run", body={**MONID_PINTEREST, "input": inputs})
        receipt = self.calls[-1]
        receipt.update(endpoint=MONID_PINTEREST["endpoint"], charged_micro_usd=None)
        for _ in range(MONID_POLL_ATTEMPTS):
            if not isinstance(payload, dict) or payload.get("status") not in {"RUNNING", "PENDING", "QUEUED"}:
                break
            run_id = payload.get("runId")
            if not isinstance(run_id, str) or not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", run_id):
                break
            time.sleep(1)
            payload, status = self.request("monid", "/v1/runs/" + run_id)
        if status != "ok":
            return None, status
        if (not isinstance(payload, dict) or payload.get("status") != "COMPLETED"
                or any(payload.get(k) != v for k, v in MONID_PINTEREST.items())):
            return None, "unavailable"
        cost = (payload.get("billing") or {}).get("reportedCost")
        if (not isinstance(cost, dict) or cost.get("currency") != "USD" or cost.get("unit") != "MICRO_DOLLAR"
                or type(cost.get("value")) is not int or cost["value"] < 0):
            return None, "unavailable"
        receipt["charged_micro_usd"] = cost["value"]
        if cost["value"] > MONID_PIN_CEILING or (payload.get("providerResponse") or {}).get("httpStatus") != 200:
            return None, "unavailable"
        return payload.get("output"), "ok"

    def treg_call(self, name, *, query=None, body=None):
        endpoint, method, ceiling = TREG_ENDPOINTS[name]
        if self.remaining < ceiling or "treg" in self.blocked:
            return None, "rate_limited"
        require((method == "POST") == (body is not None), "Treg route method mismatch")
        # The exact catalog route cannot be shadowed by a custom team tool.
        return self.request("treg", "/catalog/call/" + endpoint, query=query, body=body, cap=ceiling)


def setup(args):
    path = config_path(args.broker)
    raw = read_config(path)
    if args.remove:
        require(raw is not None, "No matching private settings exist.")
        write_config(path, raw, "{}\n")
        print("Removed the stored settings. The service key remains valid until revoked at the provider.")
        return
    require(raw is None or raw.strip() == b"{}" or args.replace or args.update_approvals,
            "Use --replace to rotate the key or --update-approvals to change permitted uses.")
    require(sys.stdin.isatty(), "Run setup yourself in an interactive terminal.")
    print(f"Sign in or create a key at {SIGNUP[args.broker]}")
    if args.update_approvals:
        key = settings().get(args.broker, {}).get("key")
        require(isinstance(key, str) and KEY.fullmatch(key), "Configure the key before updating approvals.")
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            prompt = "OAuth access token" if args.broker == "pinterest" else "API key"
            key = getpass.getpass(prompt + " (hidden): ").strip()
        require(KEY.fullmatch(key), "Enter only the provider API key.")
    value = {"key": key}
    for scope in APPROVALS[args.broker]:
        label = "the intended upstream data sources" if scope == "treg" else scope.title()
        if scope == "pinterest":
            label = "Pinterest (written permission for platform insights, AI processing and local reports)"
        answer = input(f"Have you confirmed permission to use {label} through this service for analysis and local retention? [y/N] ")
        approved = answer.strip().lower() == "y"
        if approved and scope == "treg":
            budget = usd(DEFAULT_TREG_BUDGET)
            approved = input(f"Authorize Treg wallet use up to USD {budget} by default in each run? [y/N] ").strip().lower() == "y"
        if approved and args.broker == "monid" and scope == "pinterest":
            approved = input("Authorize paid Pinterest searches using the Monid estimate (default USD 0.01 per run)? [y/N] ").strip().lower() == "y"
        value[f"{scope}_approved"] = approved
    write_config(path, raw, json.dumps(value) + "\n")
    print("Saved owner-only settings. No research or billing calls were made.")


def main():
    parser = SetupParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("setup", help="Configure the key in an interactive terminal")
    command.add_argument("broker", choices=SIGNUP)
    action = command.add_mutually_exclusive_group()
    for name in ("replace", "remove", "update-approvals"):
        action.add_argument("--" + name, action="store_true")
    commands.add_parser("status", help="Check private configuration without network calls")
    keyword = commands.add_parser("keyword", help="Check one keyword with Treg and SE Ranking")
    keyword.add_argument("--keyword", required=True)
    keyword.add_argument("--country", required=True)
    keyword.add_argument("--treg-budget-usd", help="Override the default Treg wallet budget for this lookup")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            setup(args)
        elif args.command == "status":
            config = settings()
            print(json.dumps({"monid": {p: readiness(config, "monid", p) for p in (*MONID_ROUTES, "pinterest")},
                              "treg": readiness(config, "treg"), "treg_pinterest": readiness(config, "treg", "pinterest"),
                              "pinterest": readiness(config, "pinterest", "pinterest")}))
        else:
            from broker_evidence import keyword_lookup

            _, budget = run_limits(treg_budget_usd=args.treg_budget_usd)
            print(json.dumps(keyword_lookup(settings({"treg"}), args.keyword, args.country, budget)))
    except (ValueError, KeyError, TypeError, OSError, SetupError, getpass.GetPassWarning, EOFError):
        print("Check the requested inputs, private settings and terminal access. Credentials are never accepted as arguments.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
