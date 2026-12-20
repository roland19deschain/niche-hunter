import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/niche-hunter/scripts"))
import broker_evidence
import brokers
import research


NOW = datetime.fromisoformat("2026-03-20T12:00:00+00:00")
CONFIG = {"monid": {"key": "monid_fixture_key_private"},
          "treg": {"key": "treg_fixture_key_private", "treg_approved": True}}
TIKTOK_VIDEO = "https://www.tiktok.com/@democreator/video/12345678901234567"


def params(providers, *values):
    return research.parameters(research.parser().parse_args(["collect", "--providers", providers,
                               "--out", "unused", *values]), NOW)


def monid_fixture(request, *, blocked=False):
    data = json.loads(request.data)
    endpoint = data["endpoint"]
    payload = {"provider": "sft", "endpoint": endpoint, "price": {"amount": 0, "currency": "USD"}}
    if request.full_url.endswith("/inspect"):
        fields = ["query", "limit", "postedWithin"] if endpoint.endswith("/search") else ["videoUrl", "limit"]
        properties = dict.fromkeys(fields, {})
        if "postedWithin" in properties:
            properties["postedWithin"] = {"enum": ["this-week", "this-month"]}
        payload["inputSchema"] = {"properties": properties, "required": fields[:1]}
        if blocked:
            payload["price"]["amount"] = 0.1
    else:
        output = ([{"url": TIKTOK_VIDEO, "postedAt": "2026-03-17T00:00:00Z", "caption": "Offline notes",
                    "views": 100}, {"url": TIKTOK_VIDEO.replace("1234", "4123"), "caption": "Old notes",
                    "postedAt": "2026-01-01T00:00:00Z"}] if endpoint.endswith("/search") else
                  [{"id": "9876543210", "text": "How do notes sync?", "postedAt": "2026-03-18T00:00:00Z", "likes": 4}])
        payload.update(status="COMPLETED", providerResponse={"httpStatus": 200}, output=output)
    return 200, {}, payload


class BrokerTests(unittest.TestCase):
    def test_preflight_routes_are_optional_and_approval_is_specific(self):
        providers = ["tiktok", "reddit", "youtube", "x", "app_store"]
        plan = broker_evidence.plan(CONFIG, providers, topic="notes", budget=0)
        self.assertTrue(plan["tiktok"]["monid"]["ready"])
        self.assertFalse(plan["reddit"]["monid"]["ready"])
        self.assertFalse(plan["youtube"]["monid"]["ready"])
        self.assertFalse(plan["x"]["treg"]["ready"])
        self.assertTrue(broker_evidence.plan(CONFIG, providers, topic="notes")["x"]["treg"]["ready"])
        self.assertNotIn("app_store", plan)
        paid = broker_evidence.plan(CONFIG, ["x", "instagram"], topic="notes", budget=3000, treg_providers=["x"])
        self.assertTrue(paid["x"]["treg"]["ready"])
        self.assertNotIn("instagram", paid)

    def test_collect_cli_monid_only_keeps_date_and_comment_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            args = research.parser().parse_args(["collect", "--providers", "tiktok", "--topic", "notes",
                                                "--treg-budget-usd", "0", "--as-of", NOW.isoformat(), "--out", str(output)])
            with patch.object(brokers, "settings", return_value=CONFIG), patch.object(brokers, "fetch", side_effect=monid_fixture) as fetch:
                research.collect(args)
            result = json.loads((output / "results.json").read_text())
            source = result["sources"][0]
            self.assertEqual(source["adapter"], "monid_free_social")
            self.assertEqual([row["signal_type"] for row in source["observations"]], ["video", "comment"])
            self.assertEqual(source["actual_window"]["start_at"], "2026-03-17T00:00:00Z")
            self.assertNotIn("searchVolume", json.dumps(source))
            self.assertIn("Monid", (output / "report.md").read_text())
            self.assertEqual(result["run"]["broker_usage"]["monid_attempts"], 4)
            self.assertEqual(result["run"]["broker_usage"]["monid_data_calls"], 2)
            for call in fetch.call_args_list:
                request = call.args[0]
                self.assertEqual(urlsplit(request.full_url).hostname, "api.monid.ai")
                self.assertEqual(request.get_header("Authorization"), "Bearer " + CONFIG["monid"]["key"])
                self.assertNotIn(CONFIG["monid"]["key"], json.dumps(result))
                self.assertTrue(json.loads(request.data)["endpoint"].startswith("/free/tiktok/"))

    def test_default_monid_budget_is_shared_and_can_be_overridden(self):
        config = {**CONFIG, "monid": {**CONFIG["monid"], "reddit_approved": True, "youtube_approved": True}}
        providers = ["tiktok", "reddit", "youtube"]
        monid_calls, treg_usd = brokers.run_limits()
        plan = broker_evidence.plan(config, providers, monid_calls=monid_calls, budget=treg_usd)
        self.assertEqual([plan[item]["monid"]["planned_data_calls"] for item in providers], [7, 7, 6])
        summary = broker_evidence.plan_summary(plan, treg_usd, monid_calls)
        self.assertEqual(summary["planned_monid_data_calls"], 20)
        self.assertEqual(summary["treg_budget_usd"], "0.5")
        self.assertEqual(brokers.run_limits(4, "0.025"), (4, 25000))
        disabled = broker_evidence.plan(config, providers, monid_calls=0, budget=0)
        self.assertEqual(broker_evidence.plan_summary(disabled, 0, 0)["maximum_attempts"], 0)

    def test_monid_higher_data_limit_uses_distinct_videos_without_counting_inspect(self):
        def transport(request):
            code, headers, payload = monid_fixture(request)
            if request.full_url.endswith("/run") and payload["endpoint"].endswith("/search"):
                base = payload["output"][0]
                payload["output"] = [{**base, "url": TIKTOK_VIDEO[:-2] + str(index).zfill(2)} for index in range(20)]
            return code, headers, payload

        run = params("tiktok", "--topic", "notes")
        for limit in (20, 4):
            plan = broker_evidence.plan(CONFIG, ["tiktok"], topic="notes", budget=0, monid_calls=limit)
            net = brokers.BrokerRun(CONFIG, clock=lambda: NOW, transport=transport)
            source, _ = broker_evidence.collect_provider(net, "tiktok", plan, run, 20)
            requested = net.calls
            self.assertEqual(sum(call["operation"] == "/v1/run" for call in requested), limit)
            self.assertEqual(sum(call["operation"] == "/v1/inspect" for call in requested), 2)
            comments = [row for row in source[0]["observations"] if row["signal_type"] == "comment"]
            self.assertGreater(len(comments), 2)
            self.assertEqual(len({row["url"] for row in comments}), len(comments))

    def test_monid_refuses_price_drift_before_run_and_stops_at_quota(self):
        run = params("tiktok", "--topic", "notes")
        plan = broker_evidence.plan(CONFIG, ["tiktok"], topic="notes")
        for transport, status in ((lambda r: monid_fixture(r, blocked=True), "not_supported"),
                                  (lambda r: (429, {}, None), "rate_limited")):
            net = brokers.BrokerRun(CONFIG, clock=lambda: NOW, transport=transport)
            sources, _ = broker_evidence.collect_provider(net, "tiktok", plan, run, 20)
            self.assertEqual(sources[0]["status"], status)
            self.assertEqual(len(net.calls), 1)
            self.assertEqual(net.calls[0]["operation"], "/v1/inspect")

    def test_monid_poll_is_a_read_and_counts_against_the_attempt_cap(self):
        run_id = "01HXYZ1234567890ABCDEF1234"
        choices = {"provider": "sft", "endpoint": "/free/tiktok/search",
                   "price": {"amount": 0, "currency": "USD"}, "runId": run_id}
        paths = []

        def transport(request):
            paths.append((request.get_method(), urlsplit(request.full_url).path))
            if request.get_method() == "POST":
                return 202, {}, {**choices, "status": "RUNNING"}
            return 200, {}, {**choices, "status": "COMPLETED", "providerResponse": {"httpStatus": 200}, "output": []}

        net = brokers.BrokerRun(CONFIG, clock=lambda: NOW, transport=transport)
        with patch.object(brokers.time, "sleep"):
            result = net.monid_call("run", "tiktok", "search", {"query": "notes"}, attempts_left=2)
        self.assertEqual(result, ([], "ok"))
        self.assertEqual(paths, [("POST", "/v1/run"), ("GET", "/v1/runs/" + run_id)])
        self.assertNotIn(run_id, json.dumps(net.calls))

    def test_treg_uses_exact_read_route_and_reconciles_budget(self):
        requests = []

        def transport(request):
            requests.append(request)
            return 200, {"X-Treg-Cost-Micro": "330"}, {"tweets": [{"id": "123456", "text": "Offline notes",
                    "createdAt": "Tue Mar 17 10:00:00 +0000 2026", "lang": "en", "likeCount": 3},
                    {"id": "99999", "text": "Old post", "createdAt": "2026-02-01T00:00:00Z"}]}

        run = params("x", "--topic", "notes", "--language", "en")
        route = broker_evidence.plan(CONFIG, ["x"], topic="notes", budget=500)
        net = brokers.BrokerRun(CONFIG, budget=500, transport=transport, clock=lambda: NOW)
        first, _ = broker_evidence.collect_provider(net, "x", route, run, 10)
        second, _ = broker_evidence.collect_provider(net, "x", route, run, 10)
        self.assertEqual(len(requests), 1)
        request = requests[0]
        self.assertEqual(urlsplit(request.full_url).path, "/catalog/call/getxapi.x.search.posts")
        self.assertIn("since:2026-03-13 until:2026-03-20", parse_qs(urlsplit(request.full_url).query)["q"][0])
        self.assertEqual(request.get_header("X-treg-token"), CONFIG["treg"]["key"])
        self.assertEqual(request.get_header("X-treg-route-max-cost"), "0.0005")
        self.assertEqual(request.get_header("X-treg-route-waterfall"), "0")
        source = first[0]
        self.assertEqual([row["source_id"] for row in source["observations"]], ["123456"])
        self.assertEqual(source["usage"]["treg_wallet_micro_usd"], 330)
        self.assertEqual(second[0]["status"], "rate_limited")
        self.assertEqual(second[0]["usage"]["external_calls"], 0)

    def test_missing_treg_receipt_stops_all_later_treg_calls(self):
        net = brokers.BrokerRun(CONFIG, budget=25000, transport=lambda request: (200, {}, {"tweets": []}))
        self.assertEqual(net.treg_call("x", query={"q": "notes"})[1], "unavailable")
        self.assertEqual(net.treg_call("instagram", body={"query": "notes"})[1], "rate_limited")
        summary = broker_evidence.usage_summary(net, {"treg_budget_usd": "0.025", "maximum_attempts": 2})
        self.assertEqual(summary["treg_attempts"], 1)
        self.assertTrue(summary["treg_charge_unknown"])

    def test_treg_uses_default_budget_for_multiple_pages_and_stops_on_repeated_cursor(self):
        cursors = []

        def transport(request):
            query = parse_qs(urlsplit(request.full_url).query)
            cursors.append(query.get("cursor"))
            return 200, {"X-Treg-Cost-Micro": "330"}, {"has_more": True, "next_cursor": "same-next-token",
                "tweets": [{"id": str(len(cursors)), "text": "Offline notes", "createdAt": "2026-03-17T00:00:00Z"}]}

        run = params("x", "--topic", "notes")
        _, budget = brokers.run_limits()
        plan = broker_evidence.plan(CONFIG, ["x"], budget=budget, topic="notes", maximum=20)
        net = brokers.BrokerRun(CONFIG, budget=budget, clock=lambda: NOW, transport=transport)
        sources, _ = broker_evidence.collect_provider(net, "x", plan, run, 20)
        self.assertEqual(cursors, [None, ["same-next-token"]])
        self.assertEqual(len(sources[0]["observations"]), 2)
        self.assertEqual(sources[0]["usage"]["treg_wallet_micro_usd"], 660)
        self.assertNotIn("same-next-token", json.dumps(sources[0]))

    def test_cli_applies_default_treg_budget_without_an_override_flag(self):
        reply = (200, {"X-Treg-Cost-Micro": "330"}, {"tweets": [
            {"id": "1234", "text": "Offline notes", "createdAt": "2026-03-17T00:00:00Z"}]})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            args = research.parser().parse_args(["collect", "--providers", "x", "--topic", "notes",
                                                "--as-of", NOW.isoformat(), "--out", str(output)])
            with patch.object(brokers, "settings", return_value=CONFIG), patch.object(brokers, "fetch", return_value=reply) as fetch:
                research.collect(args)
            result = json.loads((output / "results.json").read_text())
            self.assertEqual(result["run"]["broker_usage"]["treg_budget_usd"], "0.5")
            self.assertEqual(result["run"]["broker_usage"]["known_treg_wallet_charge_usd"], "0.00033")
            fetch.assert_called_once()

    def test_distinct_routes_merge_duplicate_posts_and_keep_alternative_measurements(self):
        run = params("instagram", "--topic", "notes")
        native = research.source_result("instagram", run, "instagram_graph_api")
        alternate = research.source_result("instagram", run, "treg_instagram")
        row = {"id": "native:1", "source_id": "1234", "retrieved_at": "2026-03-20T00:00:00Z",
               "signal_type": "video", "url": "https://www.instagram.com/p/demo-code/", "measurements": []}
        native["observations"] = [row]
        alternate["observations"] = [{**row, "id": "broker:1", "source_id": "demo-code",
                                      "url": "https://www.instagram.com/reel/demo-code/", "measurements": [{"value": 5}]}]
        merged = broker_evidence.merge_sources(native, [alternate], 20)
        self.assertEqual(len(merged["observations"]), 1)
        self.assertEqual(merged["observations"][0]["id"], "native:1")
        self.assertEqual(merged["observations"][0]["evidence_routes"][1]["measurements"], [{"value": 5}])
        self.assertEqual(merged["counts"]["duplicates"], 1)
        self.assertEqual(merged["counts"]["unique_before_limit"], 1)
        self.assertEqual(merged["counts"]["cross_route_duplicates"], 1)
        from reporting import sample_text, LABELS
        report = sample_text(merged, 1, LABELS)
        self.assertIn("unique before merge limit: 1", report)
        self.assertIn("repeat deliveries: 1", report)

    def test_merge_retains_route_specific_filter_counts(self):
        run = params("google_trends", "--topic", "notes")
        native = research.source_result("google_trends", run, "rss")
        alternate = research.source_result("google_trends", run, "treg_google_trends")
        native["counts"]["topic_filtered"] = 4
        alternate["counts"]["region_filtered"] = 2
        for first, second in ((native, alternate), (alternate, native)):
            merged = broker_evidence.merge_sources(first, [second], 20)
            self.assertEqual(merged["counts"]["topic_filtered"], 4)
            self.assertEqual(merged["counts"]["region_filtered"], 2)

    def test_treg_trends_respects_web_youtube_property_and_exclusive_dates(self):
        def transport(request):
            values = {key: items[0] for key, items in parse_qs(urlsplit(request.full_url).query).items()}
            self.assertEqual(values["date"], "2026-03-13 2026-03-19")
            return 200, {"X-Treg-Cost-Micro": "15000"}, {"search_parameters": values, "related_queries": {
                "top": [{"query": "offline notes", "value": "75", "extracted_value": 75}],
                "rising": [{"query": "offline notes", "value": "+100%", "extracted_value": 100}]}}
        for provider in ("google_trends", "youtube"):
            net = brokers.BrokerRun(CONFIG, budget=18000, transport=transport, clock=lambda: NOW)
            run = params(provider, "--topic", "notes", "--region", "GB")
            route = broker_evidence.plan(CONFIG, [provider], topic="notes", budget=18000)
            sources, scopes = broker_evidence.collect_provider(net, provider, route, run, 10)
            self.assertEqual(sources[0]["observations"][0]["title"], "offline notes")
            query = parse_qs(urlsplit(sources[0]["observations"][0]["url"]).query)
            self.assertEqual(query.get("gprop"), ["youtube"] if provider == "youtube" else None)
            self.assertEqual(scopes[0]["delivery"], "treg_serpapi")
            self.assertEqual(sources[0]["usage"]["new_paid_spending_usd"], 0.015)
