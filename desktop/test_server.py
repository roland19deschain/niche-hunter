"""Synthetic Desktop transport and report checks. No real keys or endpoints are used."""

import io
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import httpx
from pypdf import PdfReader

from desktop import server

KEYS = {"tokconnect": "fixture-tokconnect-key", "youtube_api_key": "fixture-youtube-key",
        "serpapi_api_key": "fixture-serpapi-key"}
VIDEO = "abcdefghijk"
ANALYSIS = {"schema_version": "0.1.0", "summary": "Synthetic review only.", "gaps": [],
            "findings": [], "hypotheses": []}


def review_feed(url, *entries):
    return json.dumps({"feed": {"id": {"label": url}, "entry": list(entries)}}).encode()


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "reports"
        self.desktop = server.DesktopResearch(KEYS, self.root, dict.fromkeys(server.QUOTA_DEFAULTS, 1))

    async def collect(self, **changes):
        args = {"providers": "tiktok,youtube", "days": 7, "start": None, "end": None, "timezone": None,
                "topic": "synthetic", "region": None, "language": None, "free_tokconnect_credits": 1,
                "free_serpapi_searches": 1, "youtube_search_calls": 1, "youtube_comment_units": 1,
                "max_records": 20, "imports": []}
        return await self.desktop.collect(**{**args, **changes})

    async def test_monid_combines_with_tokconnect_and_survives_topic_finalization(self):
        key = "fixture-monid-secret-key"
        with patch.dict(os.environ, {"NICHE_HUNTER_MONID_KEY": key}, clear=True):
            keys = server.injected_keys()
            self.assertNotIn("NICHE_HUNTER_MONID_KEY", os.environ)
        free = server.DesktopResearch(keys, self.root)
        with patch.object(server.brokers, "fetch", side_effect=AssertionError("preflight network call")):
            check = free.status("tiktok", topic="synthetic")["providers"][0]
            self.assertEqual((check["ready"], check["route"], check["native_ready"]), (True, "monid", False))
        self.desktop = server.DesktopResearch({**keys, "tokconnect": KEYS["tokconnect"]}, self.root)
        published = server.research.iso(server.now() - timedelta(days=2))
        capture = {"schema_version": "0.1.0", "external_calls": 1, "new_paid_spending_usd": 0,
                   "calls": [{"tool": "demand_find_topics", "arguments": {"method": "search"},
                              "retrieved_at": server.research.iso(server.now()), "response": {
                                  "data": {"topics": [{"queryId": "topic-a", "queryText": "Synthetic topic candidate"}]}}}]}

        def monid(request):
            self.assertEqual(request.get_header("Authorization"), "Bearer " + key)
            endpoint = json.loads(request.data)["endpoint"]
            payload = {"provider": "sft", "endpoint": endpoint, "price": {"amount": 0, "currency": "USD"}}
            target = "query" if endpoint.endswith("/search") else "videoUrl"
            if request.full_url.endswith("/inspect"):
                payload["inputSchema"] = {"properties": {target: {}}, "required": [target]}
            else:
                output = [{"url": "https://www.tiktok.com/@demo/video/12345678901234567",
                           "caption": "Synthetic video", "postedAt": published}] if target == "query" else []
                payload.update(status="COMPLETED", providerResponse={"httpStatus": 200}, output=output)
            return 200, {}, payload

        with patch.object(server.brokers, "fetch", side_effect=monid) as free_requests:
            with patch.object(server, "collect_tokconnect", new_callable=AsyncMock, return_value=capture):
                result = await self.collect(providers="tiktok")
            source = result["sources"][0]
            self.assertEqual({row["adapter"] for row in source["provenance"]["routes"]},
                             {"monid_free_social", "tokconnect_mcp_search_v1"})
            self.assertEqual(source["usage"]["external_calls"], 5)
            report = self.desktop.finalize(result["run"]["id"], ANALYSIS, [])
        self.assertEqual(free_requests.call_count, 4)
        self.assertIn("Synthetic video", report["markdown"])
        self.assertNotIn("Synthetic topic candidate", report["markdown"])
        self.assertNotIn(key, Path(report["files"]["results.json"]).read_text())

    async def test_pinterest_secrets_opt_ins_and_limits_reach_collection_and_exports(self):
        manifest = server.DESKTOP_MANIFEST
        self.assertTrue(manifest["user_config"]["pinterest_token"]["sensitive"])
        values = {"PINTEREST_TOKEN": "fixture-pinterest-oauth", "PINTEREST_APPROVED": "true",
                  "PINTEREST_CALLS_PER_RUN": "1", "TREG_KEY": "fixture-treg-key", "TREG_APPROVED": "true",
                  "TREG_PINTEREST_APPROVED": "true", "MONID_KEY": "fixture-monid-key"}
        env = {"NICHE_HUNTER_" + k: v for k, v in values.items()}
        self.assertTrue(env.keys() <= manifest["server"]["mcp_config"]["env"].keys())
        with patch.dict(os.environ, env, clear=True):
            self.desktop = server.DesktopResearch(server.injected_keys(), self.root,
                broker_approvals=server.injected_broker_approvals(), broker_limits=server.injected_limits(server.BROKER_DEFAULTS))
            self.assertNotIn("NICHE_HUNTER_PINTEREST_TOKEN", os.environ)
        state = self.desktop.status("pinterest", pinterest_calls=4)
        self.assertEqual(state["broker_plan"]["planned_pinterest_api_calls"], 1)
        self.assertEqual(state["broker_plan"]["planned_monid_pin_searches"], 0)
        self.assertTrue(state["providers"][0]["native_ready"])
        self.assertEqual(state["providers"][0]["route"], "pinterest_trends")
        fallback = self.desktop.status("pinterest", pinterest_calls=0)["providers"][0]
        self.assertTrue(fallback["ready"])
        self.assertFalse(fallback["native_ready"])
        self.assertEqual(fallback["route"], "treg")
        self.assertFalse(self.desktop.status("pinterest", pinterest_calls=0, pinterest_search_calls=0)["ready"])
        def fetch(req):
            if urlsplit(req.full_url).hostname == "api.pinterest.com":
                return 401, {}, {}
            return 200, {"X-Treg-Cost-Micro": "1880"}, {"pins": [{"id": "456", "title": "Synthetic pin"}]}
        with patch.object(server.brokers, "fetch", side_effect=fetch) as transport:
            result = await self.collect(providers="pinterest")
        self.assertEqual(transport.call_count, 2)
        report = self.desktop.finalize(result["run"]["id"], ANALYSIS, [])
        self.assertIn("Synthetic pin", report["markdown"])
        self.assertIn("auth required", report["markdown"])
        self.assertNotIn("fixture-pinterest-oauth", json.dumps(result))
        self.assertGreater(len(PdfReader(report["files"]["report.pdf"]).pages), 0)

    def test_broker_manifest_defaults_saved_values_and_run_overrides_agree(self):
        manifest = server.DESKTOP_MANIFEST["user_config"]
        for name, value in server.BROKER_DEFAULTS.items():
            spec = manifest[f"{name}_per_run"]
            self.assertEqual((spec["type"], spec["min"], spec["default"]), ("number", 0, value))
            self.assertNotIn("max", spec)
        with patch.dict(os.environ, {"NICHE_HUNTER_MONID_CALLS_PER_RUN": "27.0",
                                    "NICHE_HUNTER_TREG_BUDGET_CENTS_PER_RUN": "15"}, clear=True):
            limits = server.injected_limits(server.BROKER_DEFAULTS)
        self.assertEqual(limits, {**server.BROKER_DEFAULTS, "monid_calls": 27, "treg_budget_cents": 15})
        desktop = server.DesktopResearch({"monid": "fixture-monid-key", "treg": "fixture-treg-key"}, self.root,
                                         broker_approvals={"treg": {"treg_approved": True}}, broker_limits=limits)
        settings = desktop.status("tiktok,x", topic="synthetic")["broker_plan"]
        self.assertEqual((settings["planned_monid_data_calls"], settings["treg_budget_usd"]), (27, "0.15"))
        zeros = desktop.status("tiktok,x", topic="synthetic", monid_calls=0, treg_budget_usd="0")["broker_plan"]
        self.assertEqual((zeros["planned_monid_data_calls"], zeros["planned_treg_calls"]), (0, 0))
        custom = desktop.status("tiktok,x", topic="synthetic", monid_calls=35, treg_budget_usd="0.75")["broker_plan"]
        self.assertEqual((custom["planned_monid_data_calls"], custom["treg_budget_usd"]), (35, "0.75"))

    async def test_youtube_csv_can_use_the_official_collector_without_serpapi(self):
        self.desktop = server.DesktopResearch({"youtube_api_key": KEYS["youtube_api_key"]}, self.root)
        now = server.now()
        run = server.research.window(now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=7),
                                     now.replace(hour=0, minute=0, second=0, microsecond=0))
        descriptor = {"property": "youtube", "scopes": [{"seed": "synthetic", "actual_window": run,
            "retrieved_at": server.research.iso(now - timedelta(seconds=1)), "csv_text": "TOP\nsynthetic notes,100\n"}]}
        status = self.desktop.status("youtube", youtube_trends_csv_supplied=True)
        self.assertTrue(status["ready"])
        self.assertEqual(status["maximum_planned_attempts"]["serpapi_searches"], 0)
        network = server.youtube.Network
        requests = []

        def send(request, timeout):
            url = urlsplit(request.full_url)
            self.assertEqual(url.hostname, "www.googleapis.com")
            requests.append(url.path)
            return io.BytesIO(b'{"items":[]}')

        with patch.object(server.youtube, "Network", side_effect=lambda *a, **k: network(*a, **k, transport=send)):
            result = await self.collect(providers="youtube", youtube_trends_csv=descriptor)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result["sources"][0]["observations"][0]["title"], "synthetic notes")
        self.assertEqual(result["run"]["desktop_budget"]["actual_attempts"]["serpapi_searches"], 0)

    async def test_optional_social_preflight_and_collection_share_private_settings(self):
        token = "fixture-linkedin-private-token"
        env = {"NICHE_HUNTER_LINKEDIN_TOKEN": token, "NICHE_HUNTER_LINKEDIN_APPROVED": "true",
               "NICHE_HUNTER_LINKEDIN_ACCOUNT_ID": "120", "NICHE_HUNTER_LINKEDIN_API_VERSION": "202601"}
        with patch.dict(os.environ, env, clear=True):
            keys = server.injected_keys()
            settings = server.injected_social_settings()
            self.assertTrue(all(name not in os.environ for name in env))
        for provider in server.social.ROUTES:
            field = server.DESKTOP_MANIFEST["user_config"][f"{provider}_token"]
            self.assertTrue(field["sensitive"])
            self.assertNotIn(provider, server.research.DEFAULT_PROVIDERS)
        self.desktop = server.DesktopResearch(keys, self.root, social_settings=settings)
        published = int((server.now() - timedelta(days=2)).timestamp()) * 1000
        with patch.object(server.social, "fetch", return_value={"id": "urn:li:share:121", "publishedAt": published,
                                                               "commentary": "A synthetic workflow."}) as fetch:
            status = self.desktop.status("linkedin")
            self.assertTrue(status["ready"])
            self.assertEqual(status["maximum_planned_attempts"]["linkedin_requests"], 2)
            self.assertFalse(self.desktop.status("x,instagram")["ready"])
            self.assertNotIn(token, json.dumps(status))
            fetch.assert_not_called()
            result = await self.collect(providers="linkedin", topic=None, max_records=1,
                                        social_targets={"linkedin": "urn:li:share:121"})
        self.assertIn("/posts/urn%3Ali%3Ashare%3A121", fetch.call_args.args[0].full_url)
        self.assertEqual(result["run"]["desktop_budget"]["actual_attempts"]["linkedin_requests"], 1)
        self.assertEqual(result["sources"][0]["observations"][0]["source_id"], "urn:li:share:121")
        self.assertNotIn(token, json.dumps(result))

    async def test_semrush_key_settings_and_local_preflight(self):
        field = server.DESKTOP_MANIFEST["user_config"]["semrush_api_key"]
        self.assertTrue(field["sensitive"])
        self.assertFalse(field.get("required", False))
        key = "synthetic-semrush-access-key"
        with patch.dict(os.environ, {"NICHE_HUNTER_SEMRUSH_KEY": key}, clear=True):
            keys = server.injected_keys()
            self.assertNotIn("NICHE_HUNTER_SEMRUSH_KEY", os.environ)
        desktop = server.DesktopResearch(keys, self.root)
        with patch.object(server.semrush, "fetch", side_effect=AssertionError("unexpected provider call")):
            status = desktop.status("app_store")
            self.assertTrue(status["ready"])
            self.assertTrue(status["optional_checks"]["semrush"]["key_configured"])
            self.assertFalse(status["optional_checks"]["semrush"]["ready"])
            self.assertNotIn(key, json.dumps(status))
            blocked = await desktop.semrush_keyword("synthetic", "US")
            self.assertEqual((blocked["status"], blocked["external_calls"]), ("not_supported", 0))
            missing = await self.desktop.semrush_keyword("synthetic", "US")
            self.assertEqual((missing["status"], missing["external_calls"]), ("unconfigured", 0))
        tools = await server.make_server(desktop).list_tools()
        keyword_tool = next(item for item in tools if item.name == "niche_hunter_semrush_keyword")
        self.assertEqual(set(keyword_tool.inputSchema["properties"]), {"keyword", "country"})

    async def test_semrush_keyword_metrics_and_secret_handling(self):
        key = "synthetic-semrush-access-key"
        desktop = server.DesktopResearch({"semrush": key}, self.root, semrush_approved=True)
        meta = {"success": True, "country": "UK", "keyword": "synthetic notes", "month": "2026-10"}
        data = {"search_volume": 0, "cpc": 1245, "keyword_difficulty": 74, "competitive_density": 78,
                "intents": ["COMMERCIAL"], "serp_features": ["PEOPLE_ALSO_ASK"], "trends": [22, 80]}
        responses = [
            {"meta": meta, "data": data},
            {"meta": meta, "data": {"intents": [], "serp_features": [], "trends": []}},
            HTTPError(server.semrush.ENDPOINT, 401, key, None, None),
            HTTPError(server.semrush.ENDPOINT, 307, "Redirect", {"Location": "https://example.org/redirect"}, None),
            {"meta": meta, "data": {**data, "ignored": key}},
        ]
        with patch.object(server.semrush, "fetch", side_effect=responses) as fetch:
            with self.assertRaisesRegex(ValueError, "credentials"):
                await desktop.semrush_keyword(key, "GB")
            outputs = [await desktop.semrush_keyword("synthetic notes", "gb") for _ in responses]

        requests = [call.args[0] for call in fetch.call_args_list]
        self.assertEqual(len(requests), len(responses))
        self.assertTrue(all(request.get_method() == "GET"
                            and request.full_url.split("?")[0] == server.semrush.ENDPOINT
                            and request.get_header("Authorization") == "Apikey " + key
                            and parse_qs(urlsplit(request.full_url).query) == {
                                "keyword": ["synthetic notes"], "country": ["UK"]}
                            for request in requests))
        self.assertEqual([item["status"] for item in outputs],
                         ["ok", "no_data", "auth_required", "unavailable", "unavailable"])
        self.assertEqual(outputs[0]["metrics"]["search_volume"], 0)
        self.assertEqual(outputs[0]["metrics"]["cpc_usd"], 12.45)
        self.assertEqual(outputs[0]["snapshot_month"], "2026-10")
        self.assertEqual(outputs[0]["documented_units_per_lookup"], 20)
        self.assertTrue(all(item["external_calls"] == 1 for item in outputs))
        self.assertNotIn(key, json.dumps(outputs))
        self.assertFalse(self.root.exists())

    async def test_preflight_blocks_default_reddit_and_explicit_zero_overrides(self):
        with patch.object(server, "collect_tokconnect", new_callable=AsyncMock) as tiktok:
            result = await self.collect(providers="reddit,tiktok,youtube,chatgpt")
            self.assertFalse(result["ready"])
            with self.assertRaisesRegex(ValueError, "exclude YouTube"):
                await self.collect(free_serpapi_searches=0)
            with self.assertRaisesRegex(ValueError, "exclude YouTube"):
                await self.collect(youtube_comment_units=0)
            with self.assertRaisesRegex(ValueError, "credentials"):
                await self.collect(topic=KEYS["tokconnect"])
        tiktok.assert_not_called()
        self.assertFalse(self.root.exists())

    async def test_public_sources_need_no_keys_and_report_attempts_and_snapshot_coverage(self):
        self.desktop = server.DesktopResearch({}, self.root)
        selected = "app_store,google_trends"
        self.assertTrue(self.desktop.status(selected)["ready"])
        app = {"trackId": 123, "trackName": "Synthetic notes", "sellerName": "Synthetic publisher",
               "price": 0, "currency": "GBP", "averageUserRating": 4.5, "userRatingCount": 42}
        rss = b'''<rss xmlns:ht="urn:fixture"><channel><item><title>Synthetic notes</title>
            <pubDate>Sun, 01 Nov 2026 12:00:00 GMT</pubDate><ht:approx_traffic>1,000+</ht:approx_traffic>
            </item></channel></rss>'''
        def storefront(url, headers=None):
            if "/customerreviews/" in url:
                date = server.research.iso(server.now() - timedelta(days=2))
                before = server.research.iso(server.now() - timedelta(days=8))
                row = {"id": {"label": "101"}, "updated": {"label": date}, "im:rating": {"label": "2"},
                       "title": {"label": "Offline request"}, "content": {"label": "Add offline sync."},
                       "author": {"name": {"label": "synthetic-reviewer"}}, "im:version": {"label": "1.2"}}
                return review_feed(url, row, {**row, "id": {"label": "102"}, "updated": {"label": before}})
            return rss if "trends.google.com" in url else json.dumps({"results": [app]}).encode()

        with patch("public_sources.fetch", side_effect=storefront) as fetch:
            result = await self.collect(providers=selected, topic="notes", region="CA",
                                        hunt_mode="trend_hunt",
                                        app_store_region="GB", google_trends_region="AU")
        self.assertEqual([urlsplit(call.args[0]).hostname for call in fetch.call_args_list],
                         ["itunes.apple.com", "itunes.apple.com", "trends.google.com"])
        self.assertEqual([source["effective_filters"]["region"] for source in result["sources"]], ["GB", "AU"])
        budget = result["run"]["desktop_budget"]
        self.assertEqual(budget["planned_attempts"]["app_store_requests"], 5)
        self.assertEqual(budget["actual_attempts"]["app_store_requests"], 2)
        self.assertEqual(budget["actual_attempts"]["google_trends_requests"], 1)
        review, = [row for row in result["sources"][0]["observations"] if row["signal_type"] == "app_review"]
        self.assertEqual(review["app_version"], "1.2")
        self.assertIsNone(review["published_at"])
        self.assertNotIn("synthetic-reviewer", json.dumps(result))
        self.assertTrue(all(source["status"] == "partial" and source["actual_window"]["semantics"] == "snapshot"
                            for source in result["sources"]))
        self.assertEqual(result["run"]["hunt_mode"], "trend_hunt")
        analysis = {**ANALYSIS, "presentation": {"providers": [
            {"provider": source["provider"], "conclusion": "Synthetic provider conclusion.",
             "evidence_ids": [source["observations"][0]["id"]]} for source in result["sources"]]}}
        report = self.desktop.finalize(result["run"]["id"], analysis, None)
        self.assertIn("Collection scope: Topic: notes", report["markdown"])
        self.assertNotIn("## Overall", report["markdown"])
        self.assertIn("Current snapshot", report["markdown"])
        self.assertIn("Rating: 4.50/5", report["markdown"])
        self.assertIn("Add offline sync.", report["markdown"])
        self.assertIn("Written reviews in sample: 1", report["markdown"])
        self.assertIn("1,000+", report["markdown"])

    async def test_desktop_plans_and_collects_exact_public_targets(self):
        self.desktop = server.DesktopResearch({}, self.root)
        selections = {"app_store_app": "https://apps.apple.com/gb/app/synthetic-app/id123",
                      "hacker_news_thread": "https://news.ycombinator.com/item?id=101"}
        status = self.desktop.status("app_store,hacker_news", **selections)
        self.assertTrue(status["ready"])
        planned = status["maximum_planned_attempts"]
        self.assertEqual((planned["app_store_requests"], planned["hacker_news_requests"]), (3, 1))
        story = {"id": 101, "type": "story", "title": "Synthetic thread", "children": [],
                 "created_at_i": int((server.now() - timedelta(days=2)).timestamp())}
        app = {"trackId": 123, "trackName": "Synthetic app"}

        def fetch_target(url, headers=None):
            if "/lookup?" in url:
                self.assertEqual(parse_qs(urlsplit(url).query), {"id": ["123"], "country": ["GB"]})
                return json.dumps({"results": [app]}).encode()
            if "/customerreviews/" in url:
                return review_feed(url)
            self.assertTrue(url.endswith("/items/101"))
            return json.dumps(story).encode()

        with patch("public_sources.fetch", side_effect=fetch_target) as fetch:
            result = await self.collect(providers="app_store,hacker_news", **selections)
        self.assertEqual(fetch.call_count, 3)
        sources = result["sources"]
        self.assertEqual([source["observations"][0]["source_id"] for source in sources], ["GB:123", "101"])
        self.assertEqual(result["run"]["desktop_budget"]["planned_attempts"], planned)
        toolset = await server.make_server(self.desktop).list_tools()
        for name in ("niche_hunter_status", "niche_hunter_collect"):
            tool = next(item for item in toolset if item.name == name)
            self.assertTrue(set(selections) <= tool.inputSchema["properties"].keys())

    async def test_app_store_defaults_to_two_separate_storefronts_and_keeps_available_results(self):
        self.desktop = server.DesktopResearch({}, self.root)
        self.assertEqual(self.desktop.status("app_store")["maximum_planned_attempts"]["app_store_requests"], 10)
        self.assertEqual(self.desktop.status("app_store", region="GB")["maximum_planned_attempts"]["app_store_requests"], 5)
        chart = json.dumps({"feed": {"results": [{"id": "123", "name": "Shared listing"}]}}).encode()
        for british_result in (chart, HTTPError("https://rss.marketingtools.apple.com/", 429, "limited", {}, None)):
            def storefront(url, headers=None):
                if "/customerreviews/" in url:
                    return review_feed(url)
                if "/gb/" in url and isinstance(british_result, HTTPError):
                    raise british_result
                return chart

            with patch("public_sources.fetch", side_effect=storefront) as fetch:
                result = await self.collect(providers="app_store", topic=None)
            self.assertEqual([urlsplit(call.args[0]).path.split("/")[3] for call in fetch.call_args_list[:2]], ["us", "gb"])
            source, = result["sources"]
            self.assertEqual(source["usage"]["helper_http_attempts"], 3 if isinstance(british_result, HTTPError) else 4)
            self.assertEqual(source["status"], "partial")
            report = self.desktop.finalize(result["run"]["id"], ANALYSIS, None)["markdown"]
            self.assertIn("US · Shared listing", report)
            if isinstance(british_result, HTTPError):
                self.assertIn("GB (rate_limited)", report)
                self.assertEqual(len(source["observations"]), 1)
            else:
                self.assertIn("GB · Shared listing", report)
                self.assertEqual([row["measurements"][0]["value"] for row in source["observations"]], [1, 1])
                self.assertEqual(len({row["id"] for row in source["observations"]}), 2)

    async def test_tier_1_defaults_are_separate_and_top_free_can_override_a_common_topic(self):
        self.desktop = server.DesktopResearch({}, self.root)
        chart = json.dumps({"feed": {"results": [{"id": "123", "name": "Synthetic listing"}]}}).encode()
        rss = b"<rss><channel/></rss>"
        def storefront(url, headers=None):
            if "/customerreviews/" in url:
                return review_feed(url)
            return rss if "trends.google.com" in url else chart

        with patch("public_sources.fetch", side_effect=storefront) as fetch:
            result = await self.collect(providers="app_store,google_trends", region="CA", app_store_region="tier-1",
                                        app_store_topic="", google_trends_region="tier-1")
        self.assertEqual([urlsplit(call.args[0]).path.split("/")[3] for call in fetch.call_args_list[:2]], ["us", "gb"])
        self.assertEqual(parse_qs(urlsplit(fetch.call_args_list[-1].args[0]).query), {"geo": ["US"]})
        self.assertEqual([source["effective_filters"]["topic"] for source in result["sources"]], [None, "synthetic"])
        self.assertEqual(sum(result["run"]["desktop_budget"]["actual_attempts"].values()), 5)

    async def test_provider_numbers_cannot_bypass_owner_settings(self):
        self.desktop = server.DesktopResearch(KEYS, self.root, {"youtube_comment_units": 0})
        with patch.object(server.youtube, "collect_capture") as collect:
            result = await self.collect(providers="youtube", youtube_comment_units=8)
        self.assertFalse(result["ready"])
        self.assertIn("youtube_comment_units per-run limit", result["providers"][0]["missing"])
        self.assertTrue(self.desktop.status("chatgpt")["ready"])
        self.assertTrue(self.desktop.status("youtube", ["youtube"])["ready"])
        self.assertEqual(result["extension_version"], json.loads(server.MANIFEST.read_text())["version"])
        collect.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_blank_limit_settings_use_defaults_and_explicit_values_take_precedence(self):
        with patch.dict(os.environ, {"NICHE_HUNTER_TOKCONNECT_CREDITS_PER_RUN": "",
                                    "NICHE_HUNTER_SERPAPI_SEARCHES_PER_RUN": "0",
                                    "NICHE_HUNTER_YOUTUBE_COMMENT_UNITS_PER_RUN": "8"}, clear=True):
            limits = server.injected_limits()
        self.assertEqual(limits, {"tokconnect_credits": 5, "serpapi_searches": 0,
                                  "youtube_search_calls": 5, "youtube_comment_units": 8})
        self.desktop = server.DesktopResearch(KEYS, self.root)
        status = self.desktop.status(",".join(server.research.DEFAULT_PROVIDERS), ["reddit", "meta"])
        self.assertTrue(status["ready"])
        self.assertEqual(status["limit_defaults"]["youtube_comment_units"], 5)
        self.assertEqual(sum(status["maximum_planned_attempts"].values()), 33)
        self.assertEqual(status["maximum_planned_attempts"]["youtube_comment_units"], 5)

    def test_configured_limits_accept_large_whole_numbers_without_a_ceiling(self):
        values = {"NICHE_HUNTER_TOKCONNECT_CREDITS_PER_RUN": "125",
                  "NICHE_HUNTER_SERPAPI_SEARCHES_PER_RUN": "200",
                  "NICHE_HUNTER_YOUTUBE_SEARCH_CALLS_PER_RUN": "1000.0",
                  "NICHE_HUNTER_YOUTUBE_COMMENT_UNITS_PER_RUN": "500"}
        with patch.dict(os.environ, values, clear=True):
            limits = server.injected_limits()
        self.assertEqual(limits, {"tokconnect_credits": 125, "serpapi_searches": 200,
                                  "youtube_search_calls": 1000, "youtube_comment_units": 500})
        desktop = server.DesktopResearch(KEYS, self.root, limits)
        plan = desktop.status("tiktok,youtube")["maximum_planned_attempts"]
        self.assertEqual(sum(plan.values()), 1825)
        with patch.dict(os.environ, clear=True):
            self.assertEqual(set(server.injected_limits().values()), {5})
        for invalid in ("-1", "1.5", "NaN", "Infinity", "invalid"):
            with self.subTest(value=invalid), patch.dict(os.environ, {name: invalid for name in values}, clear=True):
                self.assertEqual(set(server.injected_limits().values()), {0})

    async def test_youtube_uses_each_configured_allowance_and_saves_more_than_ten_attempts(self):
        self.desktop = server.DesktopResearch(KEYS, self.root)
        published = server.research.iso(server.now() - timedelta(days=2))
        requests = []

        def send(request, timeout):
            url = urlsplit(request.full_url)
            query = parse_qs(url.query)
            requests.append((url.hostname, url.path))
            if url.hostname == "serpapi.com":
                seed = query["q"][0]
                data = {"search_parameters": {name: query[name][0] for name in ("q", "gprop", "date", "data_type")},
                        "related_queries": {"top": [{"query": seed + " fixture", "value": "100"}]}}
            elif url.path.endswith("/search"):
                identifier = str(sum(path.endswith("/search") for _, path in requests)).zfill(11)
                data = {"items": [{"id": {"videoId": identifier}, "snippet": {
                    "title": "Synthetic tutorial", "publishedAt": published}}]}
            else:
                data = {"items": [{"snippet": {"topLevelComment": {
                    "id": "fixture-" + query["videoId"][0], "snippet": {
                        "publishedAt": published, "textDisplay": "Synthetic question", "likeCount": 1}}}}]}
            return io.BytesIO(json.dumps(data).encode())

        network = server.youtube.Network
        with patch.object(server.youtube, "Network", side_effect=lambda *args, **kwargs: network(
                *args, **kwargs, transport=send)):
            result = await self.collect(providers="youtube", topic=None, free_serpapi_searches=None,
                                        youtube_search_calls=None, youtube_comment_units=None)
        source, = result["sources"]
        self.assertEqual(source["status"], "partial")
        self.assertEqual(source["usage"]["external_calls"], 15)
        self.assertEqual(len(requests), 15)
        budget = result["run"]["desktop_budget"]
        self.assertEqual(budget["actual_attempts"]["serpapi_searches"], 5)
        self.assertEqual(budget["actual_attempts"]["youtube_search_calls"], 5)
        self.assertEqual(budget["actual_attempts"]["youtube_comment_units"], 5)
        self.assertEqual(result["run"]["limits"]["max_external_calls"], 15)
        stored = json.loads((self.root / result["run"]["id"] / "results.json").read_text())
        self.assertEqual(stored["sources"][0]["provenance"]["collection"]["external_calls"], 15)

    def test_youtube_search_and_comment_allowances_are_independent(self):
        network = server.youtube.Network(
            KEYS, 20, 5, transport=lambda *args, **kwargs: io.BytesIO(b'{"items":[]}'),
            method_limits={"related_queries": 5, "search": 1, "comment": 2})
        self.assertIsNotNone(network.request("youtube", "search", {})[0])
        self.assertIsNone(network.request("youtube", "search", {})[0])
        self.assertIsNotNone(network.request("youtube", "commentThreads", {})[0])
        self.assertIsNotNone(network.request("youtube", "comments", {})[0])
        self.assertIsNone(network.request("youtube", "commentThreads", {})[0])
        self.assertEqual(network.used, 3)

    async def test_reddit_setup_and_collection_in_both_modes(self):
        key = "synthetic-reddit-access-token"
        agent = "desktop:fixture-app:0.1 (by /u/fixture_user)"
        self.desktop = server.DesktopResearch({"reddit_token": key}, self.root, reddit_user_agent=agent)
        with patch.object(server.reddit, "fetch") as fetch:
            blocked = await self.collect(providers="reddit")
        self.assertFalse(blocked["ready"])
        fetch.assert_not_called()
        self.assertFalse(self.root.exists())
        self.assertTrue(self.desktop.status("reddit", ["reddit"])["ready"])

        self.desktop = server.DesktopResearch({"reddit_token": key}, self.root,
                                              reddit_user_agent=agent, reddit_approved=True)

        def listing(kind, items, after=None):
            return {"kind": "Listing", "data": {"children": [{"kind": kind, "data": item} for item in items],
                                               "after": after}}

        def post(post_id, days_ago, **extra):
            return {"id": post_id, "created_utc": (server.now() - timedelta(days=days_ago)).timestamp(),
                    "subreddit": "fixture", "subreddit_type": "public", "title": "Synthetic title",
                    "selftext": key, "author": "private-fixture-author", "num_comments": 3, **extra}

        posts = listing("t3", [post("a1", 2), post("a1", 2), post("b2", 8),
                               {**post("c3", 3), "subreddit_type": "private"},
                               {**post("d4", 3), "selftext": "[removed]"}], after=key)
        comments = listing("t1", [{"id": "e5", "body": "Synthetic reply",
                                    "created_utc": (server.now() - timedelta(days=1)).timestamp(),
                                    "score": -2, "link_id": "t3_a1", "parent_id": "t3_a1"}])
        for mode, ids in (("product_hunt", ["t3_a1", "t1_e5"]), ("trend_hunt", ["t3_a1", "t3_b2", "t1_e5"])):
            with self.subTest(mode=mode), patch.object(server.reddit, "fetch", side_effect=[posts, [None, comments]]) as fetch:
                result = await self.collect(providers="reddit", region="CA", hunt_mode=mode, reddit_community="r/fixture")
                requests = [call.args[0] for call in fetch.call_args_list]
            self.assertEqual([urlsplit(req.full_url).path for req in requests], ["/r/fixture/search", "/comments/a1"])
            self.assertTrue(all(urlsplit(req.full_url).netloc == "oauth.reddit.com" and key not in req.full_url
                                and req.get_header("Authorization") == "Bearer " + key for req in requests))
            self.assertEqual(requests[0].get_header("User-agent"), agent)
            source, = result["sources"]
            self.assertEqual([row["source_id"] for row in source["observations"]], ids)
            self.assertEqual(source["unsupported_filters"], ["region"])
            self.assertEqual(result["run"]["desktop_budget"]["actual_attempts"]["reddit_requests"], 2)
            self.assertNotIn(key, json.dumps(result))
            self.assertNotIn("private-fixture-author", json.dumps(result))
            if mode == "trend_hunt":
                report = self.desktop.finalize(result["run"]["id"], {**ANALYSIS, "presentation": {"providers": [
                    {"provider": "reddit", "conclusion": "Sampled discussions.",
                     "evidence_ids": [row["id"] for row in source["observations"]]}]}}, None)
                self.assertIn("Prior-window posts: 1", report["markdown"])
                self.assertIn("Page did not reach the start", report["markdown"])

    def test_reddit_limits_and_connection_error(self):
        default = server.plan_calls(server.research.DEFAULT_PROVIDERS, [], server.QUOTA_DEFAULTS)
        self.assertEqual(sum(default.values()), 38)
        self.assertEqual(default["reddit_requests"], 4)
        self.assertEqual(default["signals_downloads"], 2)
        self.assertEqual(default["youtube_comment_units"], 5)
        scoped = server.plan_calls(server.research.DEFAULT_PROVIDERS, [], server.QUOTA_DEFAULTS, region="US")
        self.assertEqual(sum(scoped.values()), 33)
        self.assertEqual(scoped["signals_downloads"], 2)

        args = server.research.parser().parse_args(["collect", "--providers", "reddit", "--out", str(self.root)])
        run = server.research.parameters(args, server.now())
        with patch.object(server.reddit, "fetch", side_effect=HTTPError(
                server.reddit.ENDPOINT, 429, "private body", {}, None)) as fetch:
            result = server.reddit.collect(run, "synthetic-token", "cli:fixture:1 (by /u/fixture)", True)
        self.assertEqual(result["status"], "rate_limited")
        self.assertEqual(result["collection"]["external_calls"], 1)
        self.assertEqual(urlsplit(fetch.call_args.args[0].full_url).path,
                         "/r/" + server.research.CATALOG["categories"][0]["reddit"][0] + "/new")
        self.assertNotIn("private body", json.dumps(result))

    async def test_meta_requires_private_token_and_passes_independent_region_and_mode(self):
        self.assertFalse(self.desktop.status("meta")["ready"])
        with patch.object(server.meta_ads, "fetch", side_effect=AssertionError("unexpected provider call")):
            blocked = await self.collect(providers="meta")
        self.assertFalse(blocked["ready"])
        self.assertFalse(self.root.exists())
        key = "synthetic-meta-access-token"
        self.desktop = server.DesktopResearch({"meta_token": key}, self.root)
        started = server.research.iso(server.now() - timedelta(days=2))
        with patch.object(server.meta_ads, "fetch", return_value={"data": [{"id": "123", "page_name": "Synthetic ad",
                "ad_delivery_start_time": started, "ad_creative_bodies": ["Fixture copy"]}]}) as fetch:
            result = await self.collect(providers="meta", region="US", meta_region="IE", hunt_mode="trend_hunt")
        source, = result["sources"]
        evidence, = source["observations"]
        self.assertEqual(result["run"]["desktop_budget"]["actual_attempts"]["meta_requests"], 1)
        self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)["ad_reached_countries"], ['["IE"]'])
        self.assertTrue(source["provenance"]["collection"]["comparison_requested"])
        report = self.desktop.finalize(result["run"]["id"], {**ANALYSIS, "presentation": {"providers": [
            {"provider": "meta", "conclusion": "One creative in the sample.", "evidence_ids": [evidence["id"]]}]}}, None)
        self.assertIn("Meta Ad Library", report["markdown"])
        self.assertIn("Fixture copy", report["markdown"])
        self.assertNotIn(key, json.dumps(result))

    def test_meta_rejects_unsupported_markets_and_keeps_baseline_and_paging_separate(self):
        run = {"topic": "notes", "region": None, "timezone": "UTC", "hunt_mode": "trend_hunt",
               "requested_window": {"start_at": "2026-10-24T00:00:00Z", "end_at": "2026-10-31T00:00:00Z"},
               "baseline_window": {"start_at": "2026-10-17T00:00:00Z"}}
        key = "synthetic-meta-token"
        response = {"data": [
            {"id": "123", "page_name": "Synthetic advertiser", "ad_delivery_start_time": "2026-10-24T00:00:00Z",
             "ad_creative_bodies": ["Echo " + key]},
            {"id": "124", "page_name": "Synthetic advertiser", "ad_delivery_start_time": "2026-10-23T00:00:00Z"},
            {"id": "125", "ad_delivery_start_time": "2026-10-31T00:00:00Z"},
        ], "paging": {"next": "https://example.org/?access_token=" + key}}
        with patch.object(server.meta_ads, "fetch", return_value=response) as fetch:
            blocked = server.meta_ads.collect(run, key, region="US")
            self.assertEqual(blocked["status"], "not_supported")
            fetch.assert_not_called()
            result = server.meta_ads.collect(run, key, region="tier-1", clock=lambda: server.now())
        fetch.assert_called_once()
        collection = result["collection"]
        self.assertEqual(collection["reached_countries"], ["DE", "FR", "IE", "NL"])
        self.assertEqual(collection["new_ads_in_sample"], {"current": 1, "baseline": 1})
        self.assertFalse(collection["comparable_periods"])
        self.assertNotIn(key, json.dumps(result))
        self.assertNotIn("example.org", json.dumps(result))

    def test_meta_quota_and_token_errors_are_reported_without_provider_text(self):
        run = {"topic": "notes", "region": "IE", "timezone": "UTC", "hunt_mode": "product_hunt",
               "requested_window": {"start_at": "2026-10-24T00:00:00Z", "end_at": "2026-10-31T00:00:00Z"},
               "baseline_window": {"start_at": "2026-10-17T00:00:00Z"}}
        for code, status in ((190, "auth_required"), (613, "rate_limited")):
            with self.subTest(code=code), patch.object(server.meta_ads, "fetch",
                    return_value={"error": {"code": code, "message": "Do not retain this provider text"}}) as fetch:
                result = server.meta_ads.collect(run, "synthetic-meta-token")
                self.assertEqual(result["status"], status)
                self.assertEqual(result["collection"]["external_calls"], 1)
                self.assertEqual(result["collection"]["delivery_date_min"], "2026-10-24")
                self.assertNotIn("Do not retain", json.dumps(result))
                fetch.assert_called_once()

    async def test_tokconnect_protocol_uses_one_fixed_bearer_authenticated_tool_call(self):
        calls = []
        actual_client = httpx.AsyncClient

        def send(request):
            self.assertEqual(str(request.url), server.TOKCONNECT_URL)
            self.assertEqual(request.headers["Authorization"], "Bearer " + KEYS["tokconnect"])
            message = json.loads(request.content)
            method = message["method"]
            calls.append(method)
            if method == "notifications/initialized":
                return httpx.Response(202)
            if method == "initialize":
                result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fixture", "version": "1.0.0"}}
            elif method == "tools/list":
                result = {"tools": [{"name": "demand_find_topics", "inputSchema": {"type": "object",
                          "required": ["method", "keyword", "limit"]}}]}
            else:
                self.assertEqual(message["params"], {"name": "demand_find_topics", "arguments":
                                 {"method": "search", "keyword": "synthetic", "limit": 20}})
                result = {"content": [], "structuredContent": {"data": {"topics": [], "hasMore": False}}}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

        def client(**options):
            return actual_client(**options, transport=httpx.MockTransport(send))

        with patch.object(server.httpx, "AsyncClient", side_effect=client):
            capture = await server.collect_tokconnect(KEYS["tokconnect"], "synthetic", 100)
        self.assertEqual(calls, ["initialize", "notifications/initialized", "tools/list", "tools/call"])
        self.assertEqual(capture["external_calls"], 1)
        self.assertEqual(len(capture["calls"]), 1)
        self.assertNotIn(KEYS["tokconnect"], json.dumps(capture))

    async def test_normalized_live_sources_finalize_with_review_and_no_second_collection(self):
        self.desktop = server.DesktopResearch(KEYS, self.root)
        published = server.research.iso(server.now() - timedelta(days=2))
        capture = {"schema_version": "0.1.0", "external_calls": 1, "new_paid_spending_usd": 0,
                   "calls": [{"tool": "demand_find_topics", "arguments": {"method": "search"},
                              "retrieved_at": server.research.iso(server.now()),
                              "response": {"data": {"hasMore": False, "topics": [
                                  {"queryId": "one", "queryText": "Synthetic candidate"},
                                  {"queryId": "two", "queryText": "Discarded candidate"}]}}}]}
        requests = []

        def send(request, timeout):
            url = urlsplit(request.full_url)
            query = parse_qs(url.query)
            requests.append((url.hostname, url.path))
            if url.hostname == "serpapi.com":
                self.assertEqual(query["api_key"], [KEYS["serpapi_api_key"]])
                self.assertEqual(query["gprop"], ["youtube"])
                data = {"search_parameters": {key: query[key][0] for key in ("gprop", "q", "date", "data_type")},
                        "related_queries": {"top": [{"query": "synthetic query", "value": "100"}]},
                        "ignored_metadata": {"key": KEYS["serpapi_api_key"]}}
            elif url.path.endswith("/search"):
                self.assertEqual(query["key"], [KEYS["youtube_api_key"]])
                data = {"items": [{"id": {"videoId": VIDEO}, "snippet": {"title": "Synthetic video",
                                  "publishedAt": published}}]}
            else:
                data = {"items": [{"snippet": {"topLevelComment": {"id": "synthetic-comment",
                    "snippet": {"publishedAt": published, "textDisplay": "Synthetic comment", "likeCount": 3}}}}]}
            return io.BytesIO(json.dumps(data).encode())

        network = server.youtube.Network

        def fixture_network(*args, **kwargs):
            return network(*args, **kwargs, transport=send)

        with patch.object(server, "collect_tokconnect", new_callable=AsyncMock, return_value=capture) as tiktok:
            with patch.object(server.youtube, "Network", side_effect=fixture_network):
                result = await self.collect(free_tokconnect_credits=None, free_serpapi_searches=None,
                                            youtube_search_calls=None, youtube_comment_units=None)
            tik, yt = result["sources"]
            self.assertTrue(tik["topic_review_pending"])
            self.assertEqual(yt["usage"]["external_calls"], 4)
            self.assertEqual([row["signal_type"] for row in yt["observations"]].count("comment"), 1)
            self.assertNotIn("free_credits_before", tik["provenance"]["collection"])
            self.assertNotIn("free_trends_calls_confirmed", yt["provenance"]["collection"])
            chosen, discarded = [row["id"] for row in tik["observations"]]
            with self.assertRaisesRegex(ValueError, "reviewed TikTok"):
                self.desktop.finalize(result["run"]["id"], ANALYSIS, None)
            invalid = {**ANALYSIS, "findings": [{"evidence_ids": [discarded]}]}
            with self.assertRaisesRegex(ValueError, "unknown evidence"):
                self.desktop.finalize(result["run"]["id"], invalid, [chosen])
            report = self.desktop.finalize(result["run"]["id"], ANALYSIS, [chosen])
        tiktok.assert_awaited_once()
        self.assertEqual(len(requests), 4)
        self.assertIn("Synthetic review only.", report["markdown"])
        pdf = PdfReader(report["files"]["report.pdf"])
        self.assertIn("Synthetic review only.", pdf.pages[0].extract_text())
        saved = Path(report["files"]["results.json"]).read_text()
        self.assertEqual([row["id"] for row in json.loads(saved)["sources"][0]["observations"]], [chosen])
        budget = json.loads(saved)["run"]["desktop_budget"]
        self.assertEqual(budget["requested_overrides"], {})
        self.assertEqual(budget["planned_attempts"]["youtube_comment_units"], 5)
        self.assertEqual(budget["actual_attempts"]["youtube_comment_units"], 2)
        self.assertEqual(budget["actual_attempts"]["serpapi_searches"], 1)
        self.assertEqual(budget["actual_attempts"]["youtube_search_calls"], 1)
        self.assertEqual(json.loads(saved)["run"]["extension_version"], self.desktop.status("youtube")["extension_version"])
        for key in KEYS.values():
            self.assertNotIn(key, saved)
            self.assertNotIn(key, report["markdown"])

    async def test_broad_youtube_seed_uses_the_existing_single_search_budget(self):
        with patch.object(server.youtube, "collect_capture", return_value={
            "schema_version": server.research.VERSION, "status": "unavailable",
            "collection": {"external_calls": 0, "new_paid_spending_usd": 0},
        }) as collect:
            with self.assertRaisesRegex(ValueError, "Use youtube_seed"):
                await self.collect(providers="youtube", youtube_seed="synthetic workflow")
            self.assertFalse(self.root.exists())
            await self.collect(providers="youtube", topic=None, youtube_seed="synthetic workflow")
        collect.assert_called_once()
        options = collect.call_args.args[1]
        self.assertEqual(options.seed, ["synthetic workflow"])
        self.assertEqual(options.max_trends_calls, 1)
        self.assertEqual(options.max_calls, 3)

    async def test_provider_echo_of_credential_is_dropped_and_attempt_is_counted(self):
        capture = {"external_calls": 1, "response": KEYS["tokconnect"]}
        with patch.object(server, "collect_tokconnect", new_callable=AsyncMock, return_value=capture):
            result = await self.collect(providers="tiktok")
        source, = result["sources"]
        self.assertEqual(source["status"], "unavailable")
        self.assertEqual(source["usage"]["external_calls"], 1)
        self.assertNotIn(KEYS["tokconnect"], json.dumps(result))
