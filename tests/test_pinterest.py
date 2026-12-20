"""Synthetic Pinterest routes. Tests never use personal settings or real network calls."""

import json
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
