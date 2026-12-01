"""Synthetic fixtures only. These tests do not validate supplier access or market demand."""

import contextlib
import copy
import importlib.util
import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

SCRIPT = Path(__file__).resolve().parents[1] / "skills/niche-hunter/scripts/research.py"
SPEC = importlib.util.spec_from_file_location("research", SCRIPT)
research = importlib.util.module_from_spec(SPEC)
sys.path.insert(0, str(SCRIPT.parent))
SPEC.loader.exec_module(research)
sys.path.pop(0)
NOW = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


def release(rows=None):
    # Deliberately synthetic values, not copied market observations.
    rows = rows or "2026-08-01,Writing,0.20\n2026-09-01,Writing,0.25\n2026-10-01,Writing,0.30\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("public_release_csv/" + research.SIGNALS_TABLE,
                         "month,topic,share_of_messages\n" + rows)
    return buffer.getvalue()


def observation(source_id="post1", published="2026-10-28T12:00:00Z"):
    return {"source_id": source_id, "url": "https://www.reddit.com/r/example/comments/" + source_id,
            "title": "Synthetic fixture", "summary": "Synthetic workflow complaint for tests only",
            "topic_terms": ["notes"], "signal_type": "discussion", "quality": "proxy_content_signal",
            "published_at": published, "metric_observed_at": "2026-10-31T12:00:00Z",
            "retrieved_at": "2026-10-31T12:00:00Z", "limitations": ["Synthetic; not live evidence"],
            "measurements": [{"name": "score", "value": None, "unit": "net_votes", "kind": "count",
                "window": {"start_at": None, "end_at": None, "timezone": "unknown", "semantics": "snapshot"},
                "missing_reason": "not provided", "methodology": "Current snapshot; no historical series"}]}


def envelope(run, rows=None):
    return {"schema_version": research.VERSION, "provider": "reddit", "adapter": "synthetic_test_fixture",
            "status": "ok", "reason": "Synthetic fixture with partial sample",
            "collection": {"external_calls": 0, "new_paid_spending_usd": 0, "pagination_complete": False},
            "rights": {"storage_permitted": True, "basis": "Synthetic test fixture, not third-party data",
                       "reference": "https://example.org/synthetic-fixture-license"},
            "effective_filters": {"topic": run["topic"], "region": None, "language": None},
            "actual_window": run["requested_window"], "limitations": ["Synthetic; no live access"],
            "observations": rows if rows is not None else [observation()]}


def decision_analysis(evidence_id, mode="discovery"):
    # A proposed search route deliberately has no channel evidence from this discussion.
    return {"schema_version": research.VERSION, "summary": "Synthetic decision scenario, not a market recommendation.",
            "research_context": {"mode": mode, "product": "Existing call-notes app" if mode == "refinement" else None,
                                 "constraints": ["Keep the MVP small"], "target_channels": ["Search"]},
            "findings": [], "gaps": ["Search intent and payment remain untested."],
            "hypotheses": [{"title": "Action-list export", "audience": "Independent consultants",
                "job": "Turn call notes into a client action list", "problem": "Retyping actions after each call",
                "alternatives": "Manual copy and paste in the synthetic scenario",
                "value_proposition": "Add action-list export to the notes workflow" if mode == "refinement"
                                     else "A focused notes-to-action-list tool",
                "product_format": "Notes utility", "minimal_mvp": "One export action and an editable preview",
                "channel": "Search", "distribution_hook": "A demonstration of one completed action list",
                "monetization": "Unknown; no payment evidence", "risks": "Proposed search route is untested",
                "experiment": "Inspect permitted search-intent evidence before proposing a channel test",
                "success_criteria": "Proposed rule: find independent relevant solution-seeking observations",
                "stop_criteria": "Defer search acquisition if no relevant intent can be established",
                "missing_data": "Search volume, channel access, and willingness to pay",
                "confidence": "low", "evidence_ids": [evidence_id],
                "opportunity": {"market": "Consultants preparing action lists after calls; geography unknown",
                    "demand_evidence_ids": [evidence_id], "channel_evidence_ids": [], "channel_fit": "untested",
                    "entry_point": "Proposed query: call notes to action list",
                    "acquisition_path": "Proposed search result → export demo → paste notes → first action list",
                    "fit_reasoning": "A narrow task is proposed; the discussion does not validate search acquisition",
                    "counterevidence": "No contrary data in this synthetic fixture; no competitor check occurred",
                    "priority": "research_more", "priority_reason": "Establish channel intent before testing acquisition"}}]}


class ResearchTests(unittest.TestCase):
    def args(self, *flags):
        return research.parser().parse_args(["collect", "--diagnostic", "--out", "/tmp/unused-test-run", *flags])

    def run_params(self, *flags):
        run = research.parameters(self.args(*flags), NOW)
        run["generated_at"] = research.iso(NOW)  # fixture clock, independent of execution host
        return run

    def test_default_complete_days_and_explicit_14_days(self):
        run = self.run_params("--timezone", "UTC")
        self.assertEqual(run["providers"], ["reddit", "tiktok", "chatgpt", "youtube", "app_store", "google_trends", "meta"])
        self.assertEqual(run["requested_window"]["start_at"], "2026-10-25T00:00:00Z")
        self.assertEqual(run["requested_window"]["end_at"], "2026-11-01T00:00:00Z")
        self.assertFalse(run["includes_partial_day"])
        run = self.run_params("--days", "14")
        self.assertEqual(run["requested_window"]["start_at"], "2026-10-18T00:00:00Z")
        self.assertEqual(run["timezone_reason"], "disclosed_UTC_fallback")

    def test_calendar_days_across_dst_and_nonoverlapping_baseline(self):
        # A TZif v1 fixture with spring-forward and fall-back transitions.
        transitions = (datetime(2026, 3, 29, 1, tzinfo=timezone.utc),
                       datetime(2026, 10, 25, 1, tzinfo=timezone.utc))
        abbreviations = b"STD\0DST\0"
        header = b"TZif" + b"\0" * 16 + struct.pack(">6I", 0, 0, 0, 2, 2, len(abbreviations))
        transition_data = struct.pack(">2i2B", *(int(value.timestamp()) for value in transitions), 1, 0)
        offsets = struct.pack(">iBBiBB", 3600, 0, 0, 7200, 1, 4)
        zone = ZoneInfo.from_file(io.BytesIO(header + transition_data + offsets + abbreviations), key="Test/DST")
        with patch.object(research, "ZoneInfo", return_value=zone):
            run = self.run_params("--timezone", zone.key)
        current = run["requested_window"]
        self.assertEqual(current["start_at"], "2026-10-24T22:00:00Z")
        self.assertEqual(current["end_at"], "2026-10-31T23:00:00Z")
        self.assertEqual(run["baseline_window"]["start_at"], "2026-10-17T22:00:00Z")
        self.assertEqual(run["baseline_window"]["end_at"], current["start_at"])

    def test_custom_dates_and_partial_day(self):
        run = self.run_params("--start", "2026-10-01", "--end", "2026-10-15", "--timezone", "UTC")
        self.assertEqual(run["requested_window"]["end_at"], "2026-10-15T00:00:00Z")
        partial = self.run_params("--start", "2026-10-31T12:00:00Z", "--end", "2026-11-01T10:00:00Z")
        self.assertTrue(partial["includes_partial_day"])

    def test_invalid_input_before_network(self):
        cases = [("--days", "0"), ("--providers", "unimplemented"), ("--start", "2026-10-01"),
                 ("--start", "2026-10-02", "--end", "2026-10-01"),
                 ("--start", "2026-10-01", "--end", "2026-10-15", "--days", "14"),
                 ("--start", "2026-10-01T12:00:00", "--end", "2026-10-15T12:00:00"),
                 ("--start", "2026-10-01", "--end", "2027-01-01")]
        with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
            for flags in cases:
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    self.run_params(*flags)

    def test_selected_unavailable_reddit_makes_no_other_calls(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            args = self.args("--providers", "reddit", "--out", directory)
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
                research.collect(args)
            result = json.loads((Path(directory) / "results.json").read_text())
            self.assertEqual([x["provider"] for x in result["sources"]], ["reddit"])
            self.assertEqual(result["sources"][0]["status"], "unconfigured")
            with self.assertRaises(ValueError):
                research.collect(args)  # protects previous artifacts

    def test_monthly_fallback_no_future_month_and_share_units(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "release.zip"
            path.write_bytes(release())
            args = self.args("--signals-file", str(path), "--offline", "--topic", "Writing",
                             "--region", "CALLER_REGION", "--language", "CALLER_LANGUAGE")
            run = research.parameters(args, datetime(2026, 10, 15, 12, tzinfo=timezone.utc))
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
                source = research.collect_signals(run, args, Path(directory))
            self.assertEqual(source["actual_window"]["start_at"], "2026-09-01T00:00:00Z")
            self.assertEqual(source["actual_window"]["end_at"], "2026-10-01T00:00:00Z")
            self.assertEqual(source["unsupported_filters"], ["region", "language"])
            comparison = source["comparisons"][0]
            self.assertEqual(comparison["percentage_point_change"], 5.0)
            self.assertEqual(comparison["relative_change_pct"], 25.0)
            self.assertEqual(comparison["trend_classification"], "unassessed")
            self.assertIsNone(source["provenance"]["retrieved_at"])
            self.assertEqual(source["provenance"]["mode"], "offline_replay")
            self.assertEqual(source["observations"][0]["measurements"][0]["unit"], "fraction")

    def test_narrow_topic_and_offline_missing_file(self):
        args = self.args("--topic", "horoscopes")
        with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
            source = research.collect_signals(research.parameters(args, NOW), args, Path("/tmp"))
        self.assertEqual(source["status"], "not_supported")
        args = self.args("--offline")
        source = research.collect_signals(research.parameters(args, NOW), args, Path("/tmp"))
        self.assertEqual(source["status"], "unavailable")

    def test_bad_signals_does_not_stop_other_sources(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            base = Path(directory)
            path = base / "bad.zip"
            path.write_bytes(release("2026-09-01,Writing,nan\n"))
            args = self.args("--providers", "chatgpt,reddit", "--signals-file", str(path),
                             "--as-of", "2026-11-01T12:00:00Z", "--out", str(base / "run"))
            imported = base / "import.json"
            imported.write_text(json.dumps(envelope(research.parameters(args, NOW))))
            args.import_file = [str(imported)]
            research.collect(args)
            result = json.loads((base / "run/results.json").read_text())
            self.assertEqual(result["sources"][0]["status"], "unavailable")
            self.assertEqual(result["sources"][1]["counts"]["accepted"], 1)

    def test_dedup_exclusive_boundary_and_limits(self):
        run = self.run_params("--providers", "reddit", "--topic", "notes")
        rows = [observation(), observation(), observation("end", run["requested_window"]["end_at"]),
                observation("more")]
        source = research.collect_import(envelope(run, rows), run, 1)
        self.assertEqual(source["counts"], {"received": 4, "accepted": 1, "duplicates": 1,
                                           "outside_window": 1, "limited": 1})
        metric = source["observations"][0]["measurements"][0]
        self.assertIsNone(metric["value"])
        self.assertEqual(metric["missing_reason"], "not provided")

    def test_fallback_window_retained_and_no_rolling_aggregation(self):
        run = self.run_params("--providers", "tiktok", "--days", "14")
        payload = envelope(run, [])
        payload["provider"] = "tiktok"
        payload["actual_window"] = self.run_params()["requested_window"]
        payload["actual_window"]["semantics"] = "rolling"
        row = observation()
        row["signal_type"] = "topic_group"
        row["quality"] = "provider_claim_unverified"
        row["measurements"] = [{"name": "searchVolume", "value": 123, "unit": "supplier_reported_searches",
            "kind": "estimate", "window": payload["actual_window"], "methodology": "Synthetic rolling example"}]
        payload["observations"] = [row]
        source = research.collect_import(payload, run, 100)
        self.assertEqual(source["status"], "partial")
        self.assertEqual(source["actual_window"], payload["actual_window"])
        self.assertEqual(source["observations"][0]["signal_type"], "topic_group")
        self.assertEqual(source["comparisons"], [])
        self.assertEqual(source["observations"][0]["measurements"][0]["value"], 123)

    def test_rights_topic_and_extra_private_fields(self):
        run = self.run_params("--topic", "notes")
        payload = envelope(run)
        payload["rights"]["storage_permitted"] = False
        with self.assertRaises(ValueError):
            research.collect_import(payload, run, 100)
        payload = envelope(run)
        payload["effective_filters"]["topic"] = None
        self.assertEqual(research.collect_import(payload, run, 100)["status"], "not_supported")
        payload = envelope(run)
        payload["observations"][0]["author"] = "must not be retained"
        with self.assertRaises(ValueError):
            research.collect_import(payload, run, 100)

    def test_zero_and_missing_baselines(self):
        self.assertIsNone(research.change(3, 0)["relative_change_pct"])
        self.assertEqual(research.change(3, 0)["reason"], "zero_baseline")
        self.assertIsNone(research.change(3, None)["absolute_change"])
        self.assertEqual(research.change(3, 2)["relative_change_pct"], 50)

    def test_bounded_retries_and_retry_after(self):
        run = self.run_params()
        source = research.source_result("chatgpt", run)
        error = HTTPError(research.SIGNALS_URL, 429, "limited", {"Retry-After": "120"}, None)
        with patch.object(research, "urlopen", side_effect=error) as call, patch.object(research.time, "sleep") as sleep:
            self.assertIsNone(research.fetch_signals(source))
        self.assertEqual(call.call_count, 1)
        sleep.assert_not_called()
        self.assertEqual(source["status"], "rate_limited")
        source = research.source_result("chatgpt", run)
        with patch.object(research, "urlopen", side_effect=URLError("offline")) as call, patch.object(research.time, "sleep"):
            self.assertIsNone(research.fetch_signals(source))
        self.assertEqual(call.call_count, 2)
        self.assertEqual(source["usage"]["helper_http_attempts"], 2)
        source = research.source_result("chatgpt", run)
        with patch.object(research, "urlopen", side_effect=URLError("offline")) as call, patch.object(research.time, "sleep") as sleep:
            self.assertIsNone(research.fetch_signals(source, max_attempts=1))
        self.assertEqual(call.call_count, 1)
        self.assertEqual(source["usage"]["helper_http_attempts"], 1)
        sleep.assert_not_called()

    def test_budget_and_unselected_import_fail_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "import.json"
            args = self.args("--providers", "chatgpt")
            payload = envelope(research.parameters(args, NOW))
            path.write_text(json.dumps(payload))
            args.import_file = [str(path)]
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")), self.assertRaises(ValueError):
                research.collect(args)
            args.providers = "reddit,tiktok,chatgpt"
            payload["collection"]["external_calls"] = 11
            path.write_text(json.dumps(payload))
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")), self.assertRaises(ValueError):
                research.collect(args)

    def test_public_providers_share_the_existing_attempt_ceiling(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = self.args("--providers", "reddit,chatgpt,app_store,google_trends", "--region", "GB",
                             "--out", str(root / "run"))
            payload = envelope(research.parameters(args, NOW))
            payload["collection"]["external_calls"] = 7
            imported = root / "reddit.json"
            imported.write_text(json.dumps(payload))
            args.import_file = [str(imported)]
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
                with self.assertRaisesRegex(ValueError, "10 external-call run budget"):
                    research.collect(args)
            self.assertFalse((root / "run").exists())

    def test_reddit_attempt_leaves_room_for_one_signals_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = self.args("--providers", "reddit,tiktok,youtube,meta,chatgpt,app_store,google_trends",
                             "--out", str(root / "run"))
            base = envelope(research.parameters(args, NOW))
            for provider, calls in (("reddit", 1), ("tiktok", 1), ("youtube", 3), ("meta", 1)):
                payload = copy.deepcopy(base)
                payload["provider"] = provider
                payload["collection"]["external_calls"] = calls
                if provider == "reddit":
                    payload["adapter"] = "reddit_data_api"
                imported = root / f"{provider}.json"
                imported.write_text(json.dumps(payload))
                args.import_file.append(str(imported))
            state, _ = research.readiness(args)
            self.assertTrue(state["ready"])
            self.assertEqual(state["public_attempt_ceiling"],
                             {"app_store_requests": 2, "google_trends_requests": 1, "signals_downloads": 1})

    def test_hacker_news_cli_collects_dated_stories_and_comments(self):
        from urllib.parse import parse_qs, urlsplit

        with tempfile.TemporaryDirectory() as directory:
            args = self.args("--providers", "hacker_news", "--topic", "workflow", "--region", "GB",
                             "--language", "en", "--as-of", research.iso(NOW), "--out", str(Path(directory) / "run"))
            requested = research.parameters(args, NOW)["requested_window"]
            start, end = [int(research.timestamp(requested[key]).timestamp()) for key in ("start_at", "end_at")]
            story = {"objectID": "101", "created_at_i": start, "title": "Synthetic workflow",
                     "story_text": "<p>Example problem</p>", "points": 2, "num_comments": 3}
            old = {**story, "objectID": "102", "created_at_i": start - 1}
            comment = {"id": 103, "created_at_i": start + 1, "text": "<p>Manual workaround &amp; notes</p>"}
            thread = {"id": 101, "children": [comment, {**comment, "id": 104, "created_at_i": start - 1}, comment]}
            with patch("public_sources.fetch", side_effect=[json.dumps({"hits": [story, old]}).encode(),
                                                           json.dumps(thread).encode()]) as fetch:
                research.collect(args)
            url = urlsplit(fetch.call_args_list[0].args[0])
            self.assertEqual(parse_qs(url.query)["numericFilters"], [f"created_at_i>={start},created_at_i<{end}"])
            self.assertTrue(fetch.call_args_list[1].args[0].endswith("/items/101"))
            result = json.loads((Path(args.out) / "results.json").read_text())
            source, = result["sources"]
            self.assertEqual(source["usage"]["helper_http_attempts"], 2)
            self.assertEqual(source["unsupported_filters"], ["region", "language"])
            self.assertEqual(source["counts"]["outside_window"], 2)
            self.assertEqual(source["counts"]["duplicates"], 1)
            self.assertEqual(source["observations"][1]["parent_story_id"], "101")
            self.assertEqual(source["observations"][1]["summary"], "Manual workaround & notes")
            report = (Path(args.out) / "report.md").read_text()
            self.assertIn("Hacker News", report)
            self.assertIn("Manual workaround & notes", report)

    def test_app_store_target_uses_link_storefront_and_reads_only_matching_reviews(self):
        from urllib.parse import parse_qs, urlsplit

        with tempfile.TemporaryDirectory() as directory:
            args = self.args("--providers", "app_store", "--topic", "shared topic", "--app-store-app",
                             "https://apps.apple.com/gb/app/synthetic-app/id123?tracking=discard",
                             "--as-of", research.iso(NOW), "--out", str(Path(directory) / "run"))
            app = {"trackId": 123, "trackName": "Synthetic app", "version": "2.0"}
            wrong = {"trackId": 456, "trackName": "Unrelated app"}
            entry = {"id": {"label": "101"}, "updated": {"label": "2026-10-28T07:00:00Z"},
                     "im:rating": {"label": "2"}, "title": {"label": "Review"},
                     "content": {"label": "Offline sync request"}}

            def fetch_app(url, headers=None):
                parsed = urlsplit(url)
                if parsed.path == "/lookup":
                    self.assertEqual(parse_qs(parsed.query), {"id": ["123"], "country": ["GB"]})
                    return json.dumps({"results": [wrong, app]}).encode()
                self.assertIn("/gb/rss/customerreviews/", url)
                self.assertIn("/id=123/", url)
                return json.dumps({"feed": {"id": {"label": url}, "entry": [entry] if "page=1" in url else []}}).encode()

            state, _ = research.readiness(args)
            self.assertEqual(state["public_attempt_ceiling"]["app_store_requests"], 3)
            with patch("public_sources.fetch", side_effect=fetch_app) as fetch:
                research.collect(args)
            self.assertEqual(fetch.call_count, 3)
            result = json.loads((Path(args.out) / "results.json").read_text())
            source, = result["sources"]
            self.assertEqual(source["adapter"], "itunes_lookup")
            self.assertEqual(source["counts"]["accepted"], 2)
            self.assertEqual(source["provenance"]["listings"]["GB:123"]["version"], "2.0")
            self.assertEqual(source["observations"][1]["app_listing_id"], source["observations"][0]["id"])
            self.assertNotIn("tracking=discard", json.dumps(result))
            args.app_store_region = "CA"
            self.assertEqual(research.parameters(args, NOW)["public_scope"]["app_store"]["region"], "CA")
            args.app_store_app = "123"
            args.app_store_region = None
            self.assertEqual(research.readiness(args)[0]["public_attempt_ceiling"]["app_store_requests"], 6)

    def test_hacker_news_target_reads_in_window_replies_to_an_older_story(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.args("--providers", "hacker_news", "--hacker-news-thread",
                             "https://news.ycombinator.com/item?id=101", "--topic", "shared topic",
                             "--as-of", research.iso(NOW), "--out", str(Path(directory) / "run"))
            requested = research.parameters(args, NOW)["requested_window"]
            start, end = [int(research.timestamp(requested[key]).timestamp()) for key in ("start_at", "end_at")]
            thread = {"id": 101, "title": "Synthetic story",
                      "created_at": research.iso(research.datetime.fromtimestamp(start - 60, research.UTC)),
                      "children": [{"id": 102, "created_at_i": start - 1, "text": "Earlier reply", "children": [
                          {"id": 103, "created_at": requested["start_at"], "text": "In-window nested reply"}]},
                          {"id": 104, "created_at_i": end, "text": "After interval"}]}
            with patch("public_sources.fetch", return_value=json.dumps(thread).encode()) as fetch:
                research.collect(args)
            fetch.assert_called_once_with("https://hn.algolia.com/api/v1/items/101")
            source, = json.loads((Path(args.out) / "results.json").read_text())["sources"]
            self.assertEqual(source["provenance"]["threads"][0]["title"], "Synthetic story")
            self.assertEqual(source["unsupported_filters"], ["topic"])
            self.assertEqual(source["counts"]["outside_window"], 3)
            self.assertEqual([row["source_id"] for row in source["observations"]], ["103"])
            self.assertEqual(source["observations"][0]["parent_story_id"], "101")

    def test_app_store_review_pagination_deduplicates_before_preserving_listing_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.args("--providers", "app_store", "--region", "GB", "--topic", "notes",
                             "--as-of", research.iso(NOW), "--out", str(Path(directory) / "run"))
            app = {"trackId": 123, "trackName": "Synthetic notes"}
            second = {"trackId": 321, "trackName": "Alternative"}
            entry = {"id": {"label": "101"}, "updated": {"label": "2026-10-28T07:00:00Z"},
                     "im:rating": {"label": "2"}, "title": {"label": "Review"},
                     "content": {"label": "Offline sync request"}}

            def storefront(url, headers=None):
                if "/search?" in url:
                    return json.dumps({"results": [app, second]}).encode()
                if "/id=321/" in url:
                    raise HTTPError(url, 503, "unavailable", {}, None)
                self.assertEqual(headers, {"X-Apple-Store-Front": ",32"})
                return json.dumps({"feed": {"id": {"label": url}, "entry": [entry]}}).encode()

            with patch("public_sources.fetch", side_effect=storefront) as fetch:
                research.collect(args)
            source, = json.loads((Path(args.out) / "results.json").read_text())["sources"]
            self.assertEqual(fetch.call_count, 4)
            self.assertEqual(source["status"], "partial")
            self.assertEqual(source["counts"]["duplicates"], 1)
            self.assertEqual(source["actual_window"]["semantics"], "snapshot")
            self.assertEqual([row["signal_type"] for row in source["observations"]],
                             ["app_listing", "app_listing", "app_review"])
            self.assertEqual(source["provenance"]["review_samples"]["GB:321"]["status"], "unavailable")

    def test_web_search_csv_is_offline_and_keeps_the_export_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "related.csv").write_text('TOP\n"notes, shared",100\n\nRISING\n"notes, shared",Breakout\n')
            descriptor = root / "trends.json"
            descriptor.write_text(json.dumps({"property": "web", "seed": "notes", "region": "GB", "category": 5,
                "start": "2026-10-20", "end": "2026-10-27", "retrieved_at": "2026-10-28T12:00:00Z",
                "csv_file": "related.csv"}))
            output = root / "run"
            subprocess.run([sys.executable, str(SCRIPT), "collect", "--providers", "google_trends", "--offline",
                            "--topic", "notes", "--region", "CA", "--google-trends-region", "", "--google-trends-file", str(descriptor),
                            "--out", str(output)], check=True, capture_output=True)
            source, = json.loads((output / "results.json").read_text())["sources"]
            self.assertEqual(source["usage"]["helper_http_attempts"], 0)
            self.assertEqual(source["effective_filters"]["region"], "GB")
            self.assertEqual(source["actual_window"]["end_at"], "2026-10-27T00:00:00Z")
            row, = source["observations"]
            self.assertNotIn("gprop", row["url"])
            self.assertIn("cat=5", row["url"])
            self.assertEqual({m["name"]: m["value"] for m in row["measurements"]},
                             {"trends_top_index": 100, "trends_breakout_lower_bound": 5000})

    def test_meta_import_rejects_credential_bearing_snapshot_links(self):
        run = self.run_params("--providers", "meta")
        payload = envelope(run)
        payload["provider"] = "meta"
        row = payload["observations"][0]
        row.update(signal_type="ad_creative", url="https://www.facebook.com/ads/library/?id=123&access_token=synthetic")
        with self.assertRaisesRegex(ValueError, "containing only its ID"):
            research.collect_import(payload, run, 20)
        row["url"] = "https://www.facebook.com/ads/library/?id=123"
        self.assertEqual(len(research.collect_import(payload, run, 20)["observations"]), 1)

    def test_analysis_ids_and_finalize_without_recollection(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            args = self.args("--providers", "reddit", "--offline", "--out", directory)
            research.collect(args)
            run_file = Path(directory) / "results.json"
            before = run_file.read_bytes()
            analysis = {"schema_version": research.VERSION, "summary": "No available evidence.",
                        "findings": [], "hypotheses": [], "gaps": ["No permitted access"]}
            path = Path(directory) / "analysis.json"
            invalid = copy.deepcopy(analysis)
            invalid["findings"] = [{"evidence_ids": ["invented"], "confidence": "high"}]
            path.write_text(json.dumps(invalid))
            finalize_args = research.parser().parse_args(["finalize", "--run", directory, "--analysis", str(path)])
            with self.assertRaises(ValueError):
                research.finalize(finalize_args)
            self.assertEqual(run_file.read_bytes(), before)
            path.write_text(json.dumps(analysis))
            with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
                research.finalize(finalize_args)
            result = json.loads(run_file.read_text())
            self.assertEqual(result["analysis"]["status"], "complete")
            self.assertEqual(result["analysis"]["hypotheses"], [])

    def test_discovery_and_refinement_preserve_decision_chain_and_evidence(self):
        for mode in ("discovery", "refinement"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
                base = Path(directory)
                args = self.args("--providers", "reddit", "--offline", "--as-of", research.iso(NOW),
                                 "--out", str(base / "run"))
                row = observation()
                row["summary"] = "Synthetic consultant repeatedly copies action items from call notes"
                imported = base / "import.json"
                imported.write_text(json.dumps(envelope(research.parameters(args, NOW), [row])))
                args.import_file = [str(imported)]
                with patch.object(research, "urlopen", side_effect=AssertionError("unexpected network")):
                    research.collect(args)
                    result_file = base / "run/results.json"
                    before = json.loads(result_file.read_text())
                    analysis = decision_analysis(before["sources"][0]["observations"][0]["id"], mode)
                    path = base / "run/analysis.json"
                    path.write_text(json.dumps(analysis))
                    research.finalize(research.parser().parse_args(["finalize", "--run", str(base / "run"),
                                                                   "--analysis", str(path)]))
                result = json.loads(result_file.read_text())
                self.assertEqual(result["sources"], before["sources"])
                self.assertEqual(result["run"], before["run"])
                self.assertEqual(result["analysis"]["research_context"], analysis["research_context"])
                self.assertEqual(result["analysis"]["hypotheses"], analysis["hypotheses"])
                report = (base / "run/report.md").read_text()
                for value in (analysis["hypotheses"][0]["title"], analysis["hypotheses"][0]["problem"]):
                    self.assertIn(value, report)
                self.assertLess(report.index("## Reddit"), report.index("## Product ideas"))
                self.assertNotIn("## Overall", report)
                self.assertNotIn(analysis["hypotheses"][0]["opportunity"]["acquisition_path"], report)
                self.assertNotIn("Evidence appendix", report)
                self.assertTrue((base / "run/report.pdf").read_bytes().startswith(b"%PDF-"))

    def test_opportunity_rejects_unsupported_channel_claims_and_unlinked_demand(self):
        run = self.run_params("--providers", "reddit")
        source = research.collect_import(envelope(run, [observation(), observation("other")]), run, 100)
        result = {"sources": [source]}
        analysis = decision_analysis(source["observations"][0]["id"])
        invalid = []
        case = copy.deepcopy(analysis)
        case["research_context"].update(mode="refinement", product=None)
        invalid.append(case)
        case = copy.deepcopy(analysis)
        del case["hypotheses"][0]["opportunity"]
        invalid.append(case)
        for field, value in (("demand_evidence_ids", []), ("channel_fit", "supported"),
                             ("channel_evidence_ids", [source["observations"][0]["id"]]),
                             ("demand_evidence_ids", [source["observations"][1]["id"]]),
                             ("channel_evidence_ids", ["invented"]), ("priority", "guaranteed_profit")):
            case = copy.deepcopy(analysis)
            case["hypotheses"][0]["opportunity"][field] = value
            invalid.append(case)
        for index, case in enumerate(invalid):
            with self.subTest(case=index), self.assertRaises(ValueError):
                research.validate_analysis(case, result)

    def test_supported_channel_assessment_and_legacy_hypothesis_remain_usable(self):
        run = self.run_params("--providers", "reddit")
        source = research.collect_import(envelope(run), run, 100)
        result = {"sources": [source]}
        evidence_id = source["observations"][0]["id"]
        analysis = decision_analysis(evidence_id)
        analysis["hypotheses"][0]["channel"] = "Community"
        opportunity = analysis["hypotheses"][0]["opportunity"]
        opportunity.update(channel_fit="supported", channel_evidence_ids=[evidence_id],
                           entry_point="Synthetic workflow community", priority="test_next")
        self.assertEqual(research.validate_analysis(analysis, result)["hypotheses"], analysis["hypotheses"])
        del analysis["research_context"]
        del analysis["hypotheses"][0]["opportunity"]
        self.assertEqual(research.validate_analysis(analysis, result)["hypotheses"], analysis["hypotheses"])


if __name__ == "__main__":
    unittest.main()
