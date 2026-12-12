import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import claude_peer_loop as peer


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        state = patch.dict(os.environ, XDG_STATE_HOME=str(Path.cwd() / "state"))
        state.start()
        self.addCleanup(state.stop)
        Path("project").mkdir()
        os.chdir("project")
        self.git("init", "-q")
        self.commit("first")
        self.base = self.git("rev-parse", "HEAD")
        Path("code").write_text("after")
        self.git("add", "code")
        cli = patch.object(peer.shutil, "which", return_value="claude")
        cli.start()
        self.addCleanup(cli.stop)
        mock = patch.object(peer, "review", return_value=("session", "opus", "REVISE"))
        self.call = mock.start()
        self.addCleanup(mock.stop)

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit(self, msg):
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-qm", msg)

    def run_peer(self, *args, brief="goal", task="feature"):
        with patch("sys.stdin", io.StringIO(brief)), patch("sys.stdout", new_callable=io.StringIO) as out:
            peer.main(["--task", task, *args])
            return out.getvalue()

    def staged(self):
        return ["--staged", "--send", self.run_peer("--staged", "--preview").split()[-1]]

    def test_commit_and_push_reuse_only_identical_inputs(self):
        self.run_peer(*self.staged())
        self.commit("change")
        pair = ["--base", self.base, "--head", self.git("rev-parse", "HEAD")]
        self.assertIn("REVISE", self.run_peer(*pair, "--check"))
        with self.assertRaises(SystemExit):
            self.run_peer(*pair, "--check", brief="new assumption")
        self.assertEqual(self.call.call_count, 1)

    def test_changed_index_before_and_during_review(self):
        old = self.staged()
        Path("code").write_text("different")
        self.git("add", "code")
        with self.assertRaises(SystemExit):
            self.run_peer(*old)
        self.call.assert_not_called()

        def drift(*args):
            self.git("reset", "-q", "HEAD")
            return "session", "opus", "RECOMMEND"
        self.call.side_effect = drift
        with self.assertRaises(SystemExit):
            self.run_peer(*self.staged())
        self.git("add", "code")
        with self.assertRaises(SystemExit):
            self.run_peer("--staged", "--check")

    def test_reuse_across_names_and_subdirectories_then_one_rebuttal(self):
        self.run_peer()
        Path("nested").mkdir()
        os.chdir("nested")
        self.assertIn("REVISE", self.run_peer(task="renamed"))
        self.run_peer("--challenge", "session", brief="counterexample")
        self.assertNotIn("goal", self.call.call_args.args[0])
        with self.assertRaises(SystemExit):
            self.run_peer("--challenge", "session", brief="minor detail")
        self.assertEqual(self.call.call_count, 2)

    def test_timeout_and_changed_brief_spend_budget(self):
        self.call.side_effect = SystemExit("timeout")
        for i in range(4):
            with self.assertRaises(SystemExit):
                self.run_peer(brief=str(i))
        self.assertEqual(self.call.call_count, 3)

    def test_concurrent_duplicate(self):
        def concurrent(*args):
            with self.assertRaises(SystemExit):
                self.run_peer(task="other")
            return "session", "opus", "REVISE"
        self.call.side_effect = concurrent
        self.run_peer()
        self.call.assert_called_once()

    def test_challenge_preserves_undisputed_findings(self):
        self.call.side_effect = [("session", "opus", "F1 blocker"), ("session", "opus", "F2 revised")]
        self.run_peer()
        self.run_peer("--challenge", "session", brief="new evidence")
        answer = self.run_peer("--check")
        self.assertIn("F1 blocker", answer)
        self.assertIn("F2 revised", answer)

    def test_change_needs_snapshot(self):
        with self.assertRaises(SystemExit):
            self.run_peer("--kind", "change")
        self.call.assert_not_called()

    def test_missing_cli_does_not_spend_budget(self):
        with patch.object(peer.shutil, "which", return_value=None):
            for _ in range(3):
                with self.assertRaises(SystemExit):
                    self.run_peer()
        self.run_peer()
        self.call.assert_called_once()

    def test_binary_marker_in_source_is_ordinary_text(self):
        Path("code").write_text("Binary files and Subproject commit are string literals")
        self.git("add", "code")
        self.run_peer(*self.staged())
        Path("code").write_bytes(b"binary\x00")
        self.git("add", "code")
        with self.assertRaises(SystemExit):
            self.staged()

    def test_failed_challenge_does_not_restore_stale_answer(self):
        self.run_peer()
        self.call.side_effect = SystemExit("timeout")
        with self.assertRaises(SystemExit):
            self.run_peer("--challenge", "session", brief="new evidence")
        for options in (["--check"], []):
            with self.assertRaises(SystemExit):
                self.run_peer(*options)
        self.assertEqual(self.call.call_count, 2)

    def test_effort_and_cache_scope(self):
        for kind, expected in (("quick", ("sonnet", "low")), ("check", ("sonnet", "medium")),
                               ("architecture", ("opus", "xhigh"))):
            self.run_peer("--kind", kind)
            self.assertEqual(self.call.call_args.args[2:4], expected)
        for kind, expected in (("change", ("opus", "high")), ("critical", ("opus", "xhigh"))):
            self.run_peer(*self.staged(), "--kind", kind, task="code")
            self.assertEqual(self.call.call_args.args[2:4], expected)

    def test_workspace_preflight_does_not_spend_attempts(self):
        workspace = peer.state_dir() / "workspace"
        workspace.mkdir()
        stray = workspace / "unexpected"
        stray.touch()
        for _ in range(3):
            with self.assertRaisesRegex(SystemExit, "workspace"):
                self.run_peer()
        stray.unlink()
        self.run_peer()
        self.call.assert_called_once()

    def test_submodule_rejected(self):
        self.git("update-index", "--add", "--cacheinfo", "160000," + self.base + ",library")
        with self.assertRaisesRegex(SystemExit, "Submodule"):
            self.staged()


class ClaudeTests(unittest.TestCase):
    def test_isolation_and_session_identity(self):
        import json
        import uuid
        sid = str(uuid.uuid4())
        init = dict(subtype="init", session_id=sid, tools=[], mcp_servers=[], model="opus")
        result = dict(type="result", subtype="success", is_error=False, result="REVISE",
                      session_id=sid, stop_reason="end_turn")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name, GIT_DIR="/example/repo",
                         OLDPWD="/example", CLAUDE_PROJECT_DIR="/example")
        env.start()
        self.addCleanup(env.stop)
        with patch.object(peer.subprocess, "run") as run:
            run.return_value.returncode = 0
            for event, resume, stop in [(init, sid, "end_turn"), (dict(init, tools=["Bash"]), sid, "end_turn"),
                                        (init, str(uuid.uuid4()), "end_turn"), (init, sid, "max_tokens")]:
                run.return_value.stdout = json.dumps(event) + "\n" + json.dumps(dict(result, stop_reason=stop))
                if event == init and sid == resume and stop == "end_turn":
                    self.assertEqual(peer.review("private", sid, "opus", "xhigh", "claude"),
                                     (sid, "opus", "REVISE"))
                    options = run.call_args.kwargs
                    self.assertFalse(any(options["cwd"].iterdir()))
                    self.assertEqual(options["env"]["PWD"], str(options["cwd"]))
                    for key in ("GIT_DIR", "OLDPWD", "CLAUDE_PROJECT_DIR"):
                        self.assertNotIn(key, options["env"])
                    cmd = run.call_args.args[0]
                    self.assertNotIn("private", cmd)
                    self.assertIn("--strict-mcp-config", cmd)
                    self.assertEqual(cmd[cmd.index("--tools") + 1], "")
                    self.assertEqual(cmd[cmd.index("--effort") + 1], "xhigh")
                else:
                    with self.assertRaises(SystemExit):
                        peer.review("private", resume, "opus", "xhigh", "claude")
