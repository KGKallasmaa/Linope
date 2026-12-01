# -*- coding: utf-8 -*-
"""plugin-unit sample: Keenable search request and result shape."""

from __future__ import annotations

import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest import mock


def _load():
    path = Path(__file__).resolve().parents[1] / "keenable_plugin.py"
    spec = importlib.util.spec_from_file_location("keenable_plugin_leaf", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class KeenablePluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = _load()
        self.plugin._secret = lambda name: os.environ.get(name) or None

    def test_missing_key_fails_the_call(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            out = json.loads(self.plugin.load("tool", {"query": "rust async"}))
        self.assertFalse(out["success"])
        self.assertEqual(out["error"], "missing KEENABLE_API_KEY")

    def test_empty_query_fails_the_call(self) -> None:
        out = json.loads(self.plugin.load("tool", {"query": "  "}))
        self.assertFalse(out["success"])

    def test_request_and_results(self) -> None:
        seen = {}

        def fake_post(url, body, headers):
            seen.update(url=url, body=body, headers=headers)
            payload = {
                "query": body["query"],
                "mode": "pro",
                "results": [
                    {"title": "Tokio", "url": "https://tokio.rs/", "snippet": " An async runtime "},
                    {"title": "", "url": ""},
                    "not a result",
                    {"url": "https://docs.rs/tokio", "snippet": "API docs"},
                ],
            }
            return payload, b"", None

        self.plugin._post = fake_post
        with mock.patch.dict(os.environ, {"KEENABLE_API_KEY": "keen-test"}):
            out = json.loads(self.plugin.load("tool", {"query": " rust async ", "limit": 50}))
        self.assertEqual(seen["url"], "https://api.keenable.ai/v1/search")
        self.assertEqual(seen["headers"]["X-API-Key"], "keen-test")
        self.assertEqual(
            seen["body"],
            {"query": "rust async", "max_results": 10, "snippet_max_length": 500, "disable_cards": True},
        )
        self.assertTrue(out["success"])
        self.assertEqual(
            out["data"]["web"],
            [
                {"title": "Tokio", "url": "https://tokio.rs/", "description": "An async runtime", "position": 1},
                {"title": "", "url": "https://docs.rs/tokio", "description": "API docs", "position": 4},
            ],
        )

    def test_http_error_is_returned_as_error(self) -> None:
        self.plugin._post = lambda url, body, headers: (None, b"", self.plugin._error("HTTP 401: Unauthorized"))
        with mock.patch.dict(os.environ, {"KEENABLE_API_KEY": "bad"}):
            out = json.loads(self.plugin.load("tool", {"query": "q"}))
        self.assertEqual(out, {"success": False, "error": "HTTP 401: Unauthorized"})

    def test_schema_matches_the_other_providers(self) -> None:
        (schema,) = self.plugin.tool_schemas()
        self.assertEqual(schema["name"], "keenable")
        self.assertEqual(schema["parameters"]["required"], ["query"])


if __name__ == "__main__":
    unittest.main()
