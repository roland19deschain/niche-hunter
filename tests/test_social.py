"""Regression coverage for approved social routes and evidence enrichment."""

import json
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/niche-hunter/scripts"))

import reddit
import research
import social
import youtube

NOW = research.timestamp("2026-01-08T12:15:00Z")
TOKEN = "fixture-secret-token"


def run_for(provider, *, topic=None, mode="product_hunt", days=7):
    options = ["collect", "--providers", provider, "--out", "unused", "--hunt-mode", mode, "--days", str(days)]
    if topic:
        options += ["--topic", topic]
    run = research.parameters(research.parser().parse_args(options), NOW)
    run["generated_at"] = research.iso(NOW)
    return run


class SocialTests(unittest.TestCase):
    def report(self, run, source):
        analysis = {"status": "pending", "findings": [], "hypotheses": []}
        return research.build_report({"run": run, "sources": [source], "analysis": analysis})

    def test_x_requires_approval_and_clamps_recent_search(self):
        run = run_for("x", topic="export notes", mode="trend_hunt", days=14)
        transport = Mock(return_value={"data": [
            {"id": "150", "text": "Export notes with " + TOKEN, "created_at": "2026-01-07T04:00:00Z",
             "public_metrics": {"like_count": 0, "retweet_count": 8}},
            {"id": "151", "text": "Outside coverage", "created_at": "2026-01-01T04:00:00Z"},
        ]})
        result = social.collect("x", run, {"token": TOKEN}, transport=transport, clock=lambda: NOW)
        self.assertEqual(result["status"], "auth_required")
        transport.assert_not_called()
        result = social.collect("x", run, {"token": TOKEN, "approved": True}, transport=transport, clock=lambda: NOW)
        request = transport.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer " + TOKEN)
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["query"], ["export notes"])
        self.assertGreater(research.timestamp(query["start_time"][0]), NOW - timedelta(days=7))
        self.assertTrue(result["collection"]["uses_authorized_api_credits"])
        self.assertNotIn(TOKEN, json.dumps(result))
        source = research.collect_import(result, run, 20)
        evidence = source["observations"]
        self.assertIn("Uses X API credits", json.dumps(self.report(run, source)))
        self.assertEqual([row["source_id"] for row in evidence], ["150"])
        self.assertEqual(evidence[0]["measurements"][0]["value"], 0)

    def test_x_known_url_and_recent_thread_replies(self):
        self.assertEqual(social.scope("x", None, "https://x.com/account/status/120?s=20"), ("post", "120"))
        transport = Mock(side_effect=[
            {"data": {"id": "120", "text": "Archive root", "created_at": "2025-12-01T14:00:00Z"}},
            {"data": [{"id": "121", "text": "New reply", "created_at": "2026-01-07T12:00:00Z"}]},
        ])
        result = social.collect("x", run_for("x"), {"token": TOKEN, "approved": True}, target="thread:120",
                                transport=transport, clock=lambda: NOW)
        self.assertEqual(result["collection"]["external_calls"], 2)
        self.assertEqual(result["observations"][0]["signal_type"], "comment")
        query = parse_qs(urlsplit(transport.call_args.args[0].full_url).query)
        self.assertEqual(query["query"], ["conversation_id:120 -is:retweet"])

    def test_instagram_hashtag_actual_coverage_and_no_paging(self):
        run = run_for("instagram", topic="export notes")
        transport = Mock(side_effect=[
            {"data": [{"id": "200"}]},
            {"data": [{"id": "210", "caption": "A workflow", "media_type": "VIDEO",
                       "permalink": "https://www.instagram.com/reel/Fixture/"}],
             "paging": {"next": "https://unexpected.invalid/" + TOKEN}},
        ])
        result = social.collect("instagram", run, {"token": TOKEN, "approved": True, "account_id": "220"},
                                target="#workflow", transport=transport, clock=lambda: NOW)
        self.assertEqual(transport.call_count, 2)
        request = transport.call_args.args[0]
        self.assertIn("/200/recent_media?", request.full_url)
        fields = parse_qs(urlsplit(request.full_url).query)["fields"][0]
        self.assertNotIn("timestamp", fields)
        actual = research.collect_import(result, run, 20)
        self.assertEqual(actual["actual_window"]["start_at"], "2026-01-07T12:15:00Z")
        self.assertEqual(actual["actual_window"]["end_at"], "2026-01-08T12:15:00Z")
        self.assertEqual(actual["actual_window"]["semantics"], "rolling")
        self.assertEqual(actual["observations"][0]["signal_type"], "video")
        self.assertIsNone(actual["observations"][0]["published_at"])
        self.assertNotIn(TOKEN, json.dumps(actual))
        self.assertIn("#workflow", json.dumps(self.report(run, actual)))

    def test_linkedin_filters_posts_and_preserves_partial_success(self):
        run = run_for("linkedin", topic="workflow")
        transport = Mock(side_effect=[
            {"elements": [
                {"id": "urn:li:share:258", "commentary": "Other", "publishedAt": int(NOW.timestamp()) * 1000},
                {"id": "urn:li:ugcPost:260", "commentary": "Workflow limitations",
                 "publishedAt": int((NOW - timedelta(days=1)).timestamp()) * 1000},
            ]},
            HTTPError("https://api.linkedin.com/", 403, TOKEN, None, None),
        ])
        settings = {"token": TOKEN, "approved": True, "account_id": "250", "api_version": "202601"}
        result = social.collect("linkedin", run, settings, transport=transport, clock=lambda: NOW)
        requests = [call.args[0] for call in transport.call_args_list]
        self.assertEqual(requests[0].get_header("Linkedin-version"), "202601")
        self.assertEqual(requests[0].get_header("X-restli-method"), "FINDER")
        self.assertIn("socialActions/urn%3Ali%3AugcPost%3A260/comments", requests[1].full_url)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(research.collect_import(result, run, 20)["counts"]["accepted"], 1)
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_reddit_known_old_thread_retains_dated_replies(self):
        run = run_for("reddit", topic="workflow")
        old = NOW - timedelta(days=20)
        recent = NOW - timedelta(days=1)
        post = {"id": "abc", "title": "Workflow", "subreddit": "fixture",
                "subreddit_type": "public", "created_utc": old.timestamp()}
        comment = {"id": "def", "body": "Recent reply", "created_utc": recent.timestamp(),
                   "link_id": "t3_abc", "parent_id": "t3_abc"}
        transport = Mock(return_value=[{"kind": "Listing", "data": {"children": [{"kind": "t3", "data": post}]}},
                                       {"kind": "Listing", "data": {"children": [{"kind": "t1", "data": comment}]}}])
        result = reddit.collect(run, TOKEN, "test:test:1 (by /u/test)", True,
                                thread="https://www.reddit.com/r/fixture/comments/abc/", attempts=1,
                                transport=transport, clock=lambda: NOW)
        self.assertIn("/comments/abc?", transport.call_args.args[0].full_url)
        self.assertEqual(result["collection"]["external_calls"], 1)
        self.assertEqual([row["source_id"] for row in result["observations"]], ["t1_def"])

    def test_reddit_samples_distinct_threads_within_reserved_calls(self):
        run = run_for("reddit", topic="workflow")
        recent = (NOW - timedelta(days=1)).timestamp()

        def listing(kind, *rows):
            return {"kind": "Listing", "data": {"children": [{"kind": kind, "data": row} for row in rows]}}

        first = {"id": "abc", "title": "Workflow", "subreddit": "fixture",
                 "subreddit_type": "public", "created_utc": recent, "num_comments": 10}
        second = {**first, "id": "def", "num_comments": 3}
        crosspost = {**first, "id": "ghi", "crosspost_parent": "t3_abc", "num_comments": 50}
        reply = {"id": "jkl", "body": "Recent reply", "created_utc": recent,
                 "link_id": "t3_abc", "parent_id": "t3_abc"}
        other_reply = {**reply, "id": "mno", "link_id": "t3_def", "parent_id": "t3_def"}
        transport = Mock(side_effect=[listing("t3", first, second, crosspost, first),
                                      [None, listing("t1", reply)], [None, listing("t1", other_reply)]])
        result = reddit.collect(run, TOKEN, "test:test:1 (by /u/test)", True, maximum=4, attempts=3,
                                transport=transport, clock=lambda: NOW)
        paths = [urlsplit(call.args[0].full_url).path for call in transport.call_args_list]
        self.assertEqual(paths, ["/search", "/comments/abc", "/comments/def"])
        self.assertEqual([row["source_id"] for row in result["observations"]], ["t3_abc", "t3_def", "t1_jkl", "t1_mno"])
        self.assertEqual([thread["retained"] for thread in result["collection"]["comment_threads"]], [1, 1])

    def test_reddit_comment_permalink_finds_exact_nested_reply(self):
        run = run_for("reddit", topic="shared topic")
        recent = (NOW - timedelta(days=1)).timestamp()

        def listing(kind, *rows):
            return {"kind": "Listing", "data": {"children": [{"kind": kind, "data": row} for row in rows]}}

        post = {"id": "abc", "title": "Workflow", "subreddit": "fixture",
                "subreddit_type": "public", "created_utc": recent}
        reply = {"id": "def", "body": "Parent response", "created_utc": recent,
                 "link_id": "t3_abc", "parent_id": "t3_abc"}
        nested = {**reply, "id": "ghi", "parent_id": "t1_def", "body": "Exact selected reply"}
        reply["replies"] = listing("t1", nested)
        transport = Mock(return_value=[listing("t3", post), listing("t1", reply)])
        result = reddit.collect(run, TOKEN, "test:test:1 (by /u/test)", True, maximum=1,
                                thread="https://www.reddit.com/r/fixture/comments/abc/workflow/ghi/?tracking=discard",
                                transport=transport, clock=lambda: NOW)
        self.assertEqual(transport.call_count, 1)
        query = parse_qs(urlsplit(transport.call_args.args[0].full_url).query)
        self.assertEqual(query["comment"], ["ghi"])
        self.assertNotIn("tracking", query)
        self.assertEqual(result["collection"]["linked_comment_status"], "sampled")
        source = research.collect_import(result, run, 1)
        self.assertEqual([row["source_id"] for row in source["observations"]], ["t1_ghi"])
        self.assertEqual(source["unsupported_filters"], ["topic"])

    def test_transcripts_are_authorized_video_context(self):
        video = {"signal_type": "video", "url": "https://www.youtube.com/watch?v=abcdefghijk"}
        source = {"observations": [video], "limitations": [], "provenance": {}}
        descriptor = {"use_permitted": False, "transcripts": [
            {"video_id": "abcdefghijk", "segments": [{"start_seconds": 9, "text": "An authorized excerpt."}]},
            {"video_id": "missingabcd", "segments": [{"start_seconds": 0, "text": "Another excerpt."}]},
        ]}
        with self.assertRaises(ValueError):
            youtube.add_transcript_context(source, descriptor)
        descriptor["use_permitted"] = True
        with self.assertRaises(ValueError):
            youtube.add_transcript_context(source, descriptor)
        self.assertNotIn("transcript_excerpts", video)
        descriptor["transcripts"].pop()
        youtube.add_transcript_context(source, descriptor)
        self.assertEqual(video["transcript_excerpts"], descriptor["transcripts"][0]["segments"])
