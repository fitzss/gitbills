"""Offline unit tests for integrations/raycast/ Script Commands."""

import importlib.util
import pathlib
import unittest
import urllib.error
import urllib.request


ROOT = pathlib.Path(__file__).resolve().parents[2]
RAYCAST_DIR = ROOT / "integrations" / "raycast"


def _load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, RAYCAST_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RECEIPT = _load_module("gitbills_raycast_receipt", "gitbills-receipt.py")
QUEUE = _load_module("gitbills_raycast_queue", "gitbills-queue.py")
STANDING = _load_module("gitbills_raycast_standing", "gitbills-standing.py")


class TestRaycastReceipt(unittest.TestCase):
    def test_parse_pr_input_valid_ref_and_url(self):
        self.assertEqual(RECEIPT.parse_pr_input("vitejs/vite#24292"), ("vitejs", "vite", 24292))
        self.assertEqual(
            RECEIPT.parse_pr_input("https://github.com/fitzss/gitbills/pull/31"),
            ("fitzss", "gitbills", 31),
        )
        self.assertEqual(
            RECEIPT.parse_pr_input("https://gitbills.com/fitzss/gitbills/pull/31?format=json"),
            ("fitzss", "gitbills", 31),
        )

    def test_parse_pr_input_rejects_bad_and_traversal(self):
        for bad in [
            "",
            "owner/repo#0",
            "owner/repo#-5",
            "../etc/passwd#1",
            "http://github.com/a/b/pull/1",
            "https://evil.example/a/b/pull/1",
            "owner/repo",
        ]:
            with self.assertRaises(ValueError, msg=bad):
                RECEIPT.parse_pr_input(bad)

    def test_format_receipt_copies_full_40_hex_sha_only(self):
        sha = "a" * 40
        fixture = {
            "verdict": "pass",
            "risk_grade": "A",
            "author": "foredstudio",
            "head_sha": sha,
            "contributor_markdown": "[Receipt](https://gitbills.com/fitzss/gitbills/pull/31)",
        }
        out, clip = RECEIPT.format_receipt(fixture, fallback_ref="fitzss/gitbills#31")
        self.assertEqual(clip, f"/gitbills vouch {sha}")
        self.assertIn(f"/gitbills vouch {sha} --scout", out)
        self.assertIn("Verdict: pass (grade A)", out)

    def test_format_receipt_never_copies_short_sha(self):
        fixture = {
            "verdict": "pass",
            "risk_grade": "A",
            "author": "foredstudio",
            "head_sha": "abc1234",
            "contributor_markdown": "[Receipt](https://gitbills.com/fitzss/gitbills/pull/31)",
        }
        out, clip = RECEIPT.format_receipt(fixture)
        self.assertNotIn("/gitbills vouch abc1234", clip)
        self.assertEqual(clip, fixture["contributor_markdown"])
        self.assertIn("no valid 40-hex SHA", out)

    def test_rate_limit_shows_retry_after_ms(self):
        msg = RECEIPT.format_rate_limit({"error": "rate_limited", "retry_after_ms": 42500})
        self.assertIn("42500", msg)
        self.assertIn("retry_after_ms", msg)

    def test_redirect_handler_blocks_other_host(self):
        handler = RECEIPT.SameHostRedirectHandler()
        req = urllib.request.Request("https://gitbills.com/fitzss/gitbills/pull/1?format=json")
        with self.assertRaises(urllib.error.HTTPError):
            handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/steal")


class TestRaycastQueue(unittest.TestCase):
    def test_parse_repo_input(self):
        self.assertEqual(QUEUE.parse_repo_input("fitzss/gitbills"), "fitzss/gitbills")
        for bad in ["", "fitzss", "fitzss/gitbills/extra", "a/../b", "http://gitbills.com/a/b"]:
            with self.assertRaises(ValueError, msg=bad):
                QUEUE.parse_repo_input(bad)

    def test_format_queue_fixture(self):
        fixture = {
            "counts": {"ready": 2, "blocked": 1},
            "buckets": {
                "ready": [
                    {"number": 35, "author": "foredstudio", "verdict": "pass", "title": "Add CI adapters"},
                    {"number": 36, "author": "alice", "verdict": "pass", "title": "Fix typo"},
                ],
                "blocked": [
                    {"number": 34, "author": "bob", "verdict": "blocked_security", "title": "Unsafe curl"},
                ],
            },
        }
        out, _ = QUEUE.format_queue(fixture, "fitzss/gitbills")
        self.assertIn("Queue: fitzss/gitbills", out)
        self.assertIn("blocked=1, ready=2", out)
        self.assertIn("#35 (foredstudio, pass) Add CI adapters", out)

    def test_rate_limit_shows_retry_after_ms(self):
        self.assertIn("retry_after_ms=9000", QUEUE.format_rate_limit({"retry_after_ms": 9000}))


class TestRaycastStanding(unittest.TestCase):
    def test_parse_login_input(self):
        self.assertEqual(STANDING.parse_login_input("foredstudio"), "foredstudio")
        self.assertEqual(STANDING.parse_login_input("@foredstudio"), "foredstudio")
        for bad in ["", "-bad", "bad-", "a/b", "has space", "../admin"]:
            with self.assertRaises(ValueError, msg=bad):
                STANDING.parse_login_input(bad)

    def test_format_standing_fixture(self):
        fixture = {
            "tier": "verified",
            "external_merges": 12,
            "merge_rate": 0.92,
            "cosign_capacity": 3,
            "circuit_breaker": "closed",
        }
        out, clip = STANDING.format_standing(fixture, "foredstudio")
        self.assertIn("Tier: verified", out)
        self.assertIn("External merges: 12 (merge rate: 92.0%)", out)
        self.assertIn("Co-sign capacity: 3", out)
        self.assertIn("Circuit breaker: closed", out)
        self.assertIn("https://gitbills.com/contributors/foredstudio", clip)

    def test_raycast_headers_present_and_ascii(self):
        for fname in ("gitbills-receipt.py", "gitbills-queue.py", "gitbills-standing.py"):
            content = (RAYCAST_DIR / fname).read_text(encoding="ascii")
            self.assertIn("@raycast.schemaVersion 1", content)
            self.assertIn("@raycast.mode fullOutput", content)
            self.assertIn("@raycast.argument1", content)


if __name__ == "__main__":
    unittest.main()
