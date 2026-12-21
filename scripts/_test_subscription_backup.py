"""Offline only. All model, Telegram, and publishing calls are absent or mocked."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml
import create_task  # Load truststore before mocking subprocess.run on Windows.
import subscription_backup as b


def limit():
    return {"type": "result", "is_error": True, "result": "You've hit your weekly limit · resets Fri"}


def use(name):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name}]}}


class Backup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = [self.root / name for name in ("drafts", "posted")]
        for p in self.logs:
            p.write_text("", encoding="utf8")
        self.urls = ["https://a.example/1", "https://b.example/2"]
        self.data = [json.dumps({"facts": "fixture", "sources": self.urls}),
                     json.dumps({"caption": "X" * 120, "beat": "XX"}), '{"approved":true}']
        for p in [patch.object(b, "LOGS", self.logs),
                  patch.dict(os.environ, {"SUBSCRIPTION_DISPATCH_TOKEN": "dummy",
                                          "GITHUB_REPOSITORY": "cloudstrive6/the-filipino-standard", "RUNNER_TEMP": str(self.root),
                                          "GITHUB_OUTPUT": str(self.root / "out"), "GITHUB_RUN_ATTEMPT": "1",
                                          "GITHUB_REF": "refs/heads/main", "TFS_LIVE": "true"})]:
            p.start()
            self.addCleanup(p.stop)
        runner = patch.object(subprocess, "run")
        self.run_mock = runner.start()
        self.addCleanup(runner.stop)

    def test_quota_before_any_possible_write(self):
        self.assertEqual(b.route([use("Read"), use("WebSearch"), limit()], 1, False), "codex")

    def test_success_never_retries(self):
        self.assertEqual(b.route([{"type":"result","subtype":"success","result":"usage limit reached"}],
                                 0, True), "claude")

    def test_nonquota_and_uncertain_work_never_retries(self):
        for events in [[], [{"type":"result","is_error":True,"result":"invalid login"}],
                       [limit(), limit()], [use("Bash"), limit()], [use("Write"), limit()],
                       [use("unrecognized"), limit()], [{"type":"novel"}, limit()]]:
            with self.assertRaises(b.Hold):
                b.route(events, 1, False)
        with self.assertRaises(b.Hold):
            b.route([limit()], 1, True)
        with patch.dict(os.environ, {"GITHUB_RUN_ATTEMPT": "2"}), self.assertRaises(b.Hold):
            b.route([limit()], 1, False)

    def test_quota_handoff_signal(self):
        self.run_mock.return_value = subprocess.CompletedProcess([], 1, json.dumps(limit()), "")
        b.primary(["claude", "-p", "test"])
        self.assertEqual((self.root / "out").read_text(), "quota=true\n")

    def test_private_worker_has_no_publisher_credentials(self):
        with patch("private_relay.ask", return_value="OK") as ask:
            self.assertEqual(b.codex("test"), "OK")
            ask.assert_called_once_with("test", search=False, timeout=360, order=["codex", "grok"])
            self.run_mock.assert_not_called()

    def test_research_only(self):
        with patch("private_relay.ask", return_value="OK") as ask:
            self.assertEqual(b.codex("test", research=True), "OK")
            ask.assert_called_once_with("test", search=True, timeout=360, order=["codex", "grok"])
        with patch("private_relay.ask", side_effect=RuntimeError("missing search proof")), self.assertRaises(b.Hold):
            b.codex("test", research=True)

    def test_untrusted_branch_or_fork_rejected(self):
        for changed in [{"GITHUB_REF": "refs/heads/feature"}, {"GITHUB_REPOSITORY": "other/fork"},
                        {"SUBSCRIPTION_DISPATCH_TOKEN": ""}]:
            with patch.dict(os.environ, changed), patch("private_relay.ask") as ask, self.assertRaises(b.Hold):
                b.codex("test")
            ask.assert_not_called()

    def test_both_unavailable(self):
        with patch("private_relay.ask", side_effect=RuntimeError("service unavailable")) as ask:
            with self.assertRaises(b.Hold):
                b.run_backup("threads")
            self.assertEqual(ask.call_count, 1)
        self.assertFalse((self.root / "out").exists())

    def test_sources(self):
        for urls in [self.urls[:1], self.urls[:1]*2, [self.urls[0], "https://www.a.example/2"],
                     [self.urls[0], "http://b.example/2"]]:
            with self.assertRaises(b.Hold):
                b.source_domains(urls)

    def test_bad_caption_held(self):
        for text in ["X"*501, "Hook: XX", "XX \u2014", "XX I"]:
            with self.assertRaises(b.Hold):
                b.validate({"caption":text,"beat":"XX","sources":self.urls}, "threads", "")

    def test_live_gate_and_separate_reviewer(self):
        with patch.object(b, "codex", side_effect=self.data) as calls:
            b.run_backup("threads")
        self.assertEqual([c.kwargs.get("research", False) for c in calls.call_args_list], [True, False, False])
        self.assertEqual((self.root / "out").read_text(), "reviewed=true\n")
        self.run_mock.assert_not_called()
        for value in ["True", "false", "1", ""]:
            with patch.dict(os.environ, {"TFS_LIVE": value}):
                b.publish()
        self.run_mock.assert_not_called()
        b.publish()
        cmd = self.run_mock.call_args.args[0]
        self.assertIn("threads", cmd)
        self.assertIn("--live", cmd)
        self.assertEqual(self.run_mock.call_args.kwargs["env"]["FACTCHECK_DISABLED"], "false")

    def test_research_must_cite_todays_headline_list(self):
        news = self.root / "news.md"
        news.write_text("- 2026-12-21 | Feed | Headline | " + self.urls[0] + "\n", encoding="utf8")
        with patch.dict(os.environ, {"TFS_FRESH_NEWS": str(news)}):
            with patch.object(b, "codex", side_effect=self.data):
                b.run_backup("threads")
            self.assertEqual((self.root / "out").read_text(), "reviewed=true\n")
            (self.root / "out").unlink()
            news.write_text("- 2026-12-21 | Feed | Other | https://elsewhere.example/x\n", encoding="utf8")
            with patch.object(b, "codex", side_effect=self.data), self.assertRaises(b.Hold):
                b.run_backup("threads")
            news.write_text("- 2026-12-21 | Feed | Headline | " + self.urls[0] + "/more\n", encoding="utf8")
            with patch.object(b, "codex", side_effect=self.data), self.assertRaises(b.Hold):
                b.run_backup("threads")
            news.unlink()
            with patch.object(b, "codex", side_effect=self.data), self.assertRaises(b.Hold):
                b.run_backup("threads")
        self.assertFalse((self.root / "out").exists())

    def test_review_approval_allows_extra_notes(self):
        """Reviewer JSON with notes must still count as approved (2026-12-10 slot misses)."""
        data = self.data[:2] + [json.dumps({"approved": True, "notes": "facts hold"})]
        with patch.object(b, "codex", side_effect=data):
            b.run_backup("threads")
        self.assertEqual((self.root / "out").read_text(), "reviewed=true\n")
        self.assertTrue((self.root / "reviewed-tfs.txt").is_file())

    def test_review_failure_or_no_research_stops(self):
        for data in [self.data[:2] + ['{"approved":false}'], ['{"skip":true}']]:
            with patch.object(b, "codex", side_effect=data):
                if len(data) == 1:
                    b.run_backup("threads")
                else:
                    with self.assertRaises(b.Hold):
                        b.run_backup("threads")
        self.assertFalse((self.root / "out").exists())
        self.assertFalse((self.root / "reviewed-tfs.txt").exists())

    def test_meta_never_hands_off(self):
        with patch.object(b, "codex", side_effect=self.data):
            b.run_backup("meta")
        self.assertFalse((self.root / "out").exists())
        self.assertFalse((self.root / "reviewed-tfs.txt").exists())
        self.run_mock.assert_not_called()

    def test_workflow_boundaries(self):
        for name, target in [("agent-threads","THREADS"), ("agent-fb-ig","META"), ("subscription-smoke",None)]:
            src = (b.ROOT / ".github/workflows" / (name+".yml")).read_text(encoding="utf8")
            cfg = yaml.safe_load(src)
            self.assertEqual(cfg["concurrency"]["group"], "tfs-agent" if target else "tfs-private-smoke")
            for forbidden in ["CODEX_AUTH", "auth.json", "CODEX_HOME", "@openai/codex", "gh secret"]:
                self.assertNotIn(forbidden, src)
            self.assertIn("github.repository == 'cloudstrive6/the-filipino-standard'", src)
            self.assertIn("secrets.SUBSCRIPTION_DISPATCH_TOKEN", src)
            self.assertEqual(set(cfg[True]), {"workflow_dispatch"})
            if target:
                self.assertIn("RELAY_SOURCE_TOKEN", src)
                step = next(s for s in cfg["jobs"]["post"]["steps"] if s.get("id") == "backup")
                self.assertEqual(set(step["env"]), {"SUBSCRIPTION_DISPATCH_TOKEN", "RELAY_SOURCE_TOKEN"})
                self.assertIn("steps.primary.outputs.quota == 'true'", src)
                self.assertEqual("subscription_backup.py publish" in src, target == "THREADS")
            else:
                self.assertEqual(cfg["permissions"], {"contents":"read"})
                for forbidden in ["TFS_LIVE","RELAY_SOURCE_TOKEN","WRITE_TOKEN","THREADS_ACCESS_TOKEN","GEMINI_API_KEY",
                                  "subscription_backup.py publish","subscription_backup.py draft"]:
                    self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main()
