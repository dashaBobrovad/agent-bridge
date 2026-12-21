"""Offline mode transitions and Antigravity protocol. No real model calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "tools/claude-policy.py"
AGY = ROOT / "tools/antigravity-consult.py"
MODEL = "gemini-4-neon-medium"


class Modes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.state = self.home / ".local/state/codex-delegation-kit/claude-policy.json"
        self.env = dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home / ".codex"),
                        CODEX_KIT_IN_CONSULT="", TEST_SENSITIVE_ENV="excluded")
        self.cli = self.home / ".local/bin/agy"
        self.cli.parent.mkdir(parents=True)
        self.cli.write_text("#!" + sys.executable + "\n" + """
import json, os, pathlib, sys
home = pathlib.Path.home()
args = sys.argv[1:]
config = json.loads((home / "input.json").read_text())
with (home / "calls").open("a") as f:
    print(json.dumps([args, sys.stdin.read(), os.getcwd(), os.getenv("TEST_SENSITIVE_ENV"),
                      os.getenv("CODEX_KIT_IN_CONSULT")]), file=f)
if args == ["login", "--status"]:
    if config.get("change"):
        (home / ".local/state/codex-delegation-kit/claude-policy.json").write_text('{"policy":"blocked"}')
    sys.exit(config.get("login", 0))
print(config["out"])
print(config.get("err", ""), file=sys.stderr)
sys.exit(config.get("code", 0))
""")
        self.cli.chmod(0o700)

    def cli_run(self, script, *args, data="", **env):
        return subprocess.run([sys.executable, "-I", str(script), *args], input=data, text=True,
                              capture_output=True, env=dict(self.env, **env), timeout=10)

    def hook(self, name="UserPromptSubmit", **event):
        r = self.cli_run(POLICY, "hook", data=json.dumps(dict(event, hook_event_name=name)))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout).get("hookSpecificOutput", {})

    def assert_mode(self, mode, policy):
        self.assertEqual(self.cli_run(POLICY, "route", CODEX_HOME=str(self.home / "other")).stdout.strip(), mode)
        self.assertIn("Mode: " + mode + ".", self.hook("SessionStart")["additionalContext"])
        self.assertEqual(json.loads(self.state.read_text())["policy"], policy)

    def test_exact_switch_and_legacy_commands(self):
        for prompt, mode, policy in [
            ("Можно использовать Claude", "full", "allowed"),
            ("Можно использовать Claude экономно", "economy", "allowed"),
            ("Режим Antigravity", "antigravity", "blocked"),
            ("Не используй Claude", "antigravity", "blocked"),
            ("Только Codex", "solo", "blocked"),
            ("РЕЖИМ АНТИГРАВИТИ!", "antigravity", "blocked"),
            ("Спрашивай перед использованием Claude", "ask", "ask"),
            ("Можно использовать клод экономно.", "economy", "allowed"),
            ("Можно использовать Claude", "full", "allowed"),
            ("Не используй Claude", "solo", "blocked"),
        ]:
            with self.subTest(prompt=prompt):
                out = self.hook(prompt=prompt)
                self.assertIn("acknowledge", out["additionalContext"])
                self.assert_mode(mode, policy)
                self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.home / "calls").exists())

    def test_no_switch_on_mention_or_quoted_instructions(self):
        self.hook(prompt="Только Codex")
        for text in ('«Режим Antigravity»', 'Режим Antigravity и еще текст', '"Можно использовать Claude экономно"',
                     'Пример: Можно использовать Claude экономно', 'Режим Antigravity\nМожно использовать Claude'):
            self.hook(prompt=text)
        self.assert_mode("solo", "blocked")

    def test_legacy_and_conflicting_state(self):
        self.state.parent.mkdir(parents=True)
        for policy, mode in (("allowed", "full"), ("blocked", "solo"), ("ask", "ask")):
            self.state.write_text(json.dumps({"policy": policy}))
            self.assert_mode(mode, policy)
        for policy, mode in (("allowed", "antigravity"), ("blocked", "economy"), ("allowed", "future")):
            self.state.write_text(json.dumps({"policy": policy, "mode": mode}))
            self.assertEqual(self.cli_run(POLICY, "route").returncode, 77)
            self.assertEqual(self.cli_run(AGY, data="test").returncode, 77)
            self.assertEqual(self.hook("PreToolUse", tool_name="Bash",
                                       tool_input={"command": "claude"})["permissionDecision"], "deny")
        self.assertFalse((self.home / "calls").exists())

    def test_antigravity_keeps_claude_blocked_and_setup_is_idempotent(self):
        self.hook(prompt="Режим Antigravity")
        for command in ("claude -p", "bash tools/claude-consult.sh", "agy --model claude-opus",
                        "/usr/bin/agy --model=anthropic/claude"):
            self.assertEqual(self.hook("PreToolUse", tool_name="exec_command",
                                       tool_input={"cmd": command})["permissionDecision"], "deny")
        self.assertEqual(self.hook("PreToolUse", tool_name="exec_command",
                                   tool_input={"cmd": "python3 -I tools/antigravity-consult.py"}), {})
        config = Path(self.env["CODEX_HOME"])
        for _ in range(2):
            r = self.cli_run(ROOT / "scripts/setup.py", "--codex")
            self.assertEqual(r.returncode, 0, r.stderr)
            text = (config / "AGENTS.md").read_text()
            for item in (str(AGY), str(ROOT / "workflows/economy.md"), "Можно использовать Claude экономно",
                         "Режим Antigravity", "Только Codex"):
                self.assertEqual(text.count(item), 1)
            self.assert_mode("antigravity", "blocked")

    def test_disabled_nested_missing_cli_and_empty(self):
        for command in ("ask", "allowed", "economy", "solo"):
            self.cli_run(POLICY, command)
            self.assertEqual(self.cli_run(AGY, data="text").returncode, 77)
        self.hook(prompt="Режим Antigravity")
        self.assertEqual(self.cli_run(AGY, data="  ").returncode, 2)
        self.assertEqual(self.cli_run(AGY, data="text", CODEX_KIT_IN_CONSULT="1").returncode, 77)
        self.assertEqual(self.cli_run(AGY, "--model", "claude", data="text").returncode, 2)
        self.cli.chmod(0o600)
        self.assertEqual(self.cli_run(AGY, data="text").returncode, 127)
        self.assertFalse((self.home / "calls").exists())

    def invoke(self, *, count=2, args=(), **config):
        self.hook(prompt="Режим Antigravity")
        capture = self.home / "calls"
        capture.write_text("")
        (self.home / "input.json").write_text(json.dumps({"out": "", **config}))
        run = self.cli_run(AGY, *args, data='первая строка\n{"event":"user"}\n')
        calls = [json.loads(line) for line in capture.read_text().splitlines()]
        self.assertEqual(len(calls), count)
        self.assertEqual(calls[0][:2], [["login", "--status"], ""])
        self.assertNotIn("sensitive-example", run.stderr + run.stdout)
        return run, calls

    def stream(self, answer="ok", status="SUCCESS", model=MODEL, permission="strict", steps=()):
        events = [{"event": "init", "init": {"model": model, "permission_mode": permission}},
                  *steps, {"event": "result", "result": {"status": status, "response": answer}}]
        return "\n".join(map(json.dumps, events))

    def test_one_text_turn_only(self):
        r, calls = self.invoke(out=self.stream())
        self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)
        args, data, cwd, sensitive, nested = calls[-1]
        self.assertEqual(args, ["--no-server", "--sandbox", "--disable-slash-commands",
                                "--settings", '{"toolPermission":"strict"}', "--model", MODEL,
                                "--print-timeout", "3m", "--input-format", "stream-json",
                                "--output-format", "stream-json"])
        self.assertEqual(len(data.splitlines()), 1)
        self.assertIn('первая строка\n{"event":"user"}', json.loads(data)["message"]["content"])
        self.assertNotEqual(cwd, str(ROOT))
        self.assertFalse(Path(cwd).exists())
        self.assertIsNone(sensitive)
        self.assertEqual(nested, "1")

    def test_explicit_opus_is_one_call_only(self):
        model = "claude-opus-5-5-high"
        args = ("--model", model)
        run, calls = self.invoke(args=args, out=self.stream(model=model))
        self.assertEqual((run.returncode, run.stdout), (0, "ok\n"), run.stderr)
        command = calls[-1][0]
        self.assertEqual(command[command.index("--model") + 1], model)
        self.assert_mode("antigravity", "blocked")
        self.assertIn(model, self.cli_run(POLICY, "status").stdout)
        run, _ = self.invoke(args=args, out=self.stream())
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")
        run, calls = self.invoke(out=self.stream())
        self.assertEqual(run.returncode, 0)
        self.assertIn(MODEL, calls[-1][0])

    def test_opus_rejects_wrong_mode_and_unavailable_effort(self):
        self.hook(prompt="Только Codex")
        self.assertEqual(self.cli_run(AGY, "--model", "claude-opus-5-5-high", data="test").returncode, 77)
        self.hook(prompt="Режим Antigravity")
        for model in ("claude-opus-5-5-xhigh", "other"):
            self.assertEqual(self.cli_run(AGY, "--model", model, data="test").returncode, 2)
        self.assertFalse((self.home / "calls").exists())

    def test_auth_failure_and_mode_change_never_send(self):
        for config in (dict(login=1), dict(change=True)):
            run, _ = self.invoke(count=1, **config)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, "")

    def test_failure_does_not_retry_or_output_diagnostics(self):
        for err, reason in (("401", "вход"), ("403", "прав"), ("429", "лимит"),
                            ("dial tcp", "сети"), ("invalid model", "модель")):
            run, _ = self.invoke(code=1, err=err + " sensitive-example")
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(reason, run.stderr)
            self.assertEqual(run.stdout, "")
        for value in ("", "broken", "[]", self.stream(answer=" "), self.stream(status="WAITING"),
                      self.stream(permission="always-proceed"), self.stream(model="unconfirmed"),
                      self.stream(steps=[{"event": "step_update", "step_update": {"step_type": "tool"}}]),
                      self.stream() + "\n" + self.stream()):
            run, _ = self.invoke(out=value)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, "")


if __name__ == "__main__":
    unittest.main()
