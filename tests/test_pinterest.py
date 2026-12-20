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
