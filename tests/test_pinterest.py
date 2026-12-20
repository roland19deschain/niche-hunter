"""Synthetic Pinterest routes. Tests never use personal settings or real network calls."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_brokers import NOW, brokers, broker_evidence, params, research


class PinterestTests(unittest.TestCase):
    def test_explicit_selection_requires_a_permitted_route(self):
        self.assertNotIn("pinterest", research.DEFAULT_PROVIDERS)
        args = research.parser().parse_args(["preflight", "--providers", "pinterest"])
        self.assertFalse(research.readiness(args, ["pinterest"])[0]["ready"])
        self.assertEqual(params("pinterest", "--hunt-mode", "trend_hunt")["providers"], ["pinterest"])
        self.assertEqual(params("pinterest,x", "--exclude-providers", "pinterest")["providers"], ["x"])

    def test_oauth_only_and_complete_weeks(self):
        config = {"pinterest": {"key": "private-fixture-key", "pinterest_approved": True}}
        calls = []

        def fetch(req):
            calls.append(req)
            return 200, {}, {"trends": [{"keyword": "notes", "pct_growth_wow": -5, "pct_growth_mom": 10001,
                "time_series": {"2026-03-05": 1, "2026-03-12": 6, "2026-03-19": 8, "2026-03-26": 77}}]}

        run = params("pinterest", "--topic", "notes")
        plan = broker_evidence.plan(config, ["pinterest"], topic="notes")
        args = research.parser().parse_args(["preflight", "--providers", "pinterest", "--topic", "notes"])
        state, _ = research.readiness(args, broker_plan=plan)
        self.assertEqual(state["providers"][0]["native_route"], "pinterest_trends")
        net = brokers.BrokerRun(config, transport=fetch, clock=lambda: NOW)
        sources, _ = broker_evidence.collect_provider(net, "pinterest", plan, run, 20)
        self.assertEqual(len(calls), 3)
        self.assertEqual(urlsplit(calls[0].full_url).path, "/v5/trends/keywords/US/top/growing")
        self.assertEqual(parse_qs(urlsplit(calls[0].full_url).query)["include_keywords"], ["notes"])
        self.assertEqual(calls[0].get_header("Authorization"), "Bearer private-fixture-key")
        self.assertNotIn("private-fixture-key", json.dumps(sources))
        self.assertEqual(len(sources[0]["observations"]), 1)
        history = sources[0]["provenance"]["collection"]["keyword_history"]["US:notes"]
        self.assertEqual(history["weekly_index_by_end_date"], {"2026-03-12": 6, "2026-03-19": 8})
        self.assertEqual(len(history["ranks"]), 3)
        report = research.text_report(research.build_report({"run": run, "sources": sources, "analysis": {}}))
        self.assertIn("-5%", report)
        self.assertIn(">10,000%", report)
        self.assertIn("8/100", report)
        self.assertNotIn("6/100", report)

    def test_cli_balances_lists_and_uses_different_broad_queries(self):
        config = {name: {"key": "fixture-" + name, "pinterest_approved": True, "treg_approved": True}
                  for name in brokers.SIGNUP}
        queries = []
        def fetch(req):
            url = urlsplit(req.full_url)
            if url.hostname == "api.pinterest.com":
                category = url.path.split("/")[-1]
                return 200, {}, {"trends": [{"keyword": f"{category} {i}"} for i in range(3)]}
            if url.hostname == "treg.to":
                queries.append(parse_qs(url.query)["query"][0])
                return 200, {"X-Treg-Cost-Micro": "1880"}, {"pins": []}
            if url.path == "/v1/inspect":
                return 200, {}, {**brokers.MONID_PINTEREST,
                    "inputSchema": {"properties": {"query": {"type": "string"}}},
                    "price": {"type": "PER_CALL", "amount": 0.00188, "currency": "USD"}}
            queries.append(json.loads(req.data)["input"]["query"])
            return 200, {}, {**brokers.MONID_PINTEREST, "status": "COMPLETED",
                "billing": {"reportedCost": {"value": 1880, "unit": "MICRO_DOLLAR", "currency": "USD"}},
                "providerResponse": {"httpStatus": 200}, "output": {"pins": []}}
        options = ["--providers", "pinterest", "--max-records", "3", "--pinterest-search-calls", "1"]
        with TemporaryDirectory() as folder, patch.object(brokers, "settings", return_value=config), \
                patch.object(brokers, "fetch", side_effect=fetch) as transport, patch("builtins.print"):
            self.assertTrue(research.preflight(research.parser().parse_args(["preflight", *options])))
            transport.assert_not_called()
            research.collect(research.parser().parse_args(["collect", *options, "--out", folder]))
            result = json.loads((Path(folder) / "results.json").read_text())
            self.assertNotIn("fixture-", json.dumps(result))
            rows = result["sources"][0]["observations"]
            self.assertEqual([row["title"] for row in rows], ["growing 0", "monthly 0", "seasonal 0"])
            self.assertEqual(queries, ["growing 0", "monthly 0"])
            self.assertEqual(result["run"]["broker_usage"]["pinterest_api_calls"], 3)

    def test_denied_unsupported_or_disabled_routes_make_no_calls(self):
        for approved, region, cap in ((False, "US", 3), (True, "ZZ", 3), (True, None, 0)):
            config = {"pinterest": {"key": "private-fixture-key", "pinterest_approved": approved}}
            plan = broker_evidence.plan(config, ["pinterest"], region=region, pinterest_calls=cap)
            self.assertFalse(plan["pinterest"]["pinterest"]["ready"])
            self.assertEqual(broker_evidence.plan_summary(plan, 0, 0)["maximum_attempts"], 0)

    def test_treg_no_native_token_and_approved_budget(self):
        config = {"treg": {"key": "private-treg-key", "treg_approved": True}}
        def route(**options):
            return broker_evidence.plan(config, ["pinterest"], topic="notes", **options)
        self.assertFalse(route()["pinterest"]["treg"]["ready"])
        config["treg"]["pinterest_approved"] = True
        self.assertFalse(route(budget=0)["pinterest"]["treg"]["ready"])
        self.assertFalse(route(pinterest_search_calls=0)["pinterest"]["treg"]["ready"])
        self.assertEqual(route()["pinterest"]["treg"]["planned_attempts"], 3)
        requests = []

        def fetch(req):
            requests.append(req)
            return 200, {"X-Treg-Cost-Micro": "1880"}, {"pins": [
                {"id": 789, "title": "Notes", "created_at": "2026-03-16T00:00:00Z", "save_count": 12},
                {"id": 123, "description": "Notes snapshot", "url": "https://invalid.invalid/"},
                {"id": 456, "description": "Old pin", "created_at": "2025-03-16T00:00:00Z"}], "cursor": "same"}
        run = params("pinterest", "--topic", "notes")
        net = brokers.BrokerRun(config, budget=6000, transport=fetch, clock=lambda: NOW)
        sources, _ = broker_evidence.collect_provider(net, "pinterest", route(), run, 20)
        self.assertEqual(len(requests), 2)
        self.assertIn("query=notes", requests[0].full_url)
        self.assertEqual(requests[0].get_header("X-treg-route-max-cost"), "0.002")
        self.assertEqual([row["source_id"] for row in sources[0]["observations"]], ["789", "123"])
        text = research.text_report(research.build_report({"run":run, "sources": sources, "analysis":{}}))
        self.assertIn("Undated snapshot", text)
        self.assertIn("Saves now: 12", text)
        self.assertNotIn("invalid.invalid", json.dumps(sources))

    def test_paid_monid_inspects_price_before_spending_and_stops_on_missing_receipt(self):
        config = {"monid": {"key": "fixture-monid-123"}}
        def plan(**options):
            return broker_evidence.plan(config, ["pinterest"], **options)
        self.assertFalse(plan()["pinterest"]["monid"]["ready"])
        config["monid"]["pinterest_approved"] = True
        self.assertFalse(plan(monid_pinterest_cents=0)["pinterest"]["monid"]["ready"])
        self.assertFalse(plan(monid_calls=0)["pinterest"]["monid"]["ready"])
        self.assertNotIn("monid", plan(without_monid=True)["pinterest"])
        for price, expected in ((0.004, 1), (0.00188, 2)):
            def fetch(req):
                return 200, {}, {**brokers.MONID_PINTEREST,
                    "price": {"type": "PER_CALL", "amount": price, "currency": "USD"},
                    "inputSchema": {"properties": {"query": {"type": "string"}}}, "status": "COMPLETED"}
            net = brokers.BrokerRun(config, transport=fetch, clock=lambda: NOW)
            sources, _ = broker_evidence.collect_provider(net, "pinterest", plan(), params("pinterest"), 20)
            self.assertEqual(len(net.calls), expected)
            self.assertEqual(sources[0]["usage"]["monid_charge_unknown"], expected == 2)
            self.assertFalse(sources[0]["observations"])

    def test_three_routes_share_keywords_and_deduplicate_cross_broker_pins(self):
        config = {name: {"key": "fixture-" + name, "pinterest_approved": True, "treg_approved": True}
                  for name in brokers.SIGNUP}
        def fetch(req):
            url = urlsplit(req.full_url)
            if url.hostname == "api.pinterest.com":
                return 200, {}, {"trends": [{"keyword": "notes", "pct_growth_wow": 30}]}
            pins = {"pins": [{"id": 789, "title": "Notes", "created_at": "2026-03-16T00:00:00Z"}]}
            if url.hostname == "treg.to":
                self.assertEqual(parse_qs(url.query)["query"], ["notes"])
                return 200, {"X-Treg-Cost-Micro": "1880"}, pins
            payload = json.loads(req.data)
            if url.path == "/v1/inspect":
                return 200, {}, {**brokers.MONID_PINTEREST,
                    "inputSchema": {"properties": {"query": {"properties": {"query": {"type": "string"}}}}},
                    "price": {"type": "PER_CALL", "amount": 0.00188, "currency": "USD"}}
            self.assertEqual(payload["input"], {"query": {"query": "notes"}})
            return 200, {}, {**brokers.MONID_PINTEREST, "status": "COMPLETED",
                "billing": {"reportedCost": {"value": 1880, "unit": "MICRO_DOLLAR", "currency": "USD"}},
                "providerResponse": {"httpStatus": 200}, "output": pins}
        run = params("pinterest")
        plan = broker_evidence.plan(config, ["pinterest"], pinterest_calls=1)
        net = brokers.BrokerRun(config, budget=10000, transport=fetch, clock=lambda: NOW)
        sources, _ = broker_evidence.collect_provider(net, "pinterest", plan, run, 20)
        merged = broker_evidence.merge_sources(None, sources, 20)
        self.assertEqual(merged["counts"]["accepted"], 2)
        self.assertEqual(merged["counts"]["cross_route_duplicates"], 1)
        self.assertEqual(merged["usage"]["new_paid_spending_usd"], 0.00376)
        self.assertEqual(merged["usage"]["treg_wallet_micro_usd"], 1880)
        self.assertEqual(merged["usage"]["monid_wallet_micro_usd"], 1880)
        summary = broker_evidence.usage_summary(net, broker_evidence.plan_summary(plan, 10000, 20))
        self.assertEqual(summary["reported_monid_charge_usd"], "0.00188")
        self.assertEqual(summary["known_treg_wallet_charge_usd"], "0.00188")
        report = research.markdown_report(research.build_report({"run":run, "sources":[merged], "analysis":{}}))
        self.assertIn("Week over week: +30%", report)
        self.assertIn("repeat deliveries: 1", report)
