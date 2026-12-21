import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ConsultTests(unittest.TestCase):
    def test_codex_setup_updates_active_instructions_only(self):
        for active in ("AGENTS.md", "AGENTS.override.md"):
            with self.subTest(active=active), tempfile.TemporaryDirectory() as directory:
                config = Path(directory) / "codex home"
                config.mkdir()
                base = config / "AGENTS.md"
                base.write_text("Original base instructions.\n")
                path = config / active
                original = "Existing personal rule.\n"
                path.write_text(original)
                env = dict(os.environ, CODEX_HOME=str(config), CLAUDE_CONFIG_DIR=str(config / "claude"))
                env["HOME"] = str(config / "home")
                Path(env["HOME"]).mkdir()
                hook_settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "notchbuddy start"}]}], "OtherEvent": [{"hooks": [{"type": "command", "command": "keep me"}]}]}}
                (config / "hooks.json").write_text(json.dumps(hook_settings))
                cmd = [sys.executable, str(ROOT / "scripts/setup.py"), "--codex"]
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                installed = path.read_text()
                self.assertIn(str(ROOT / "tools/claude-consult.sh"), installed)
                self.assertIn(str(ROOT / "workflows/design.md"), installed)
                self.assertTrue((ROOT / "workflows/design.md").is_file())
                self.assertIn("claude-opus-5-5", installed)
                self.assertIn("xhigh", installed)
                self.assertIn("выбор решения, план и дизайн", installed)
                self.assertIn("до реализации", installed)
                self.assertIn("правила проекта", installed)
                self.assertIn("без обратного вызова", installed)
                self.assertIn("В режиме ALLOWED во всех проектах и новых чатах", installed)
                self.assertIn("весь рабочий пакет текущей задачи", installed)
                self.assertIn("все внутренние сведения о продукте и коде", installed)
                self.assertIn("исходники из закрытых репозиториев", installed)
                self.assertIn("в бриф, передавать фрагменты и полные файлы", installed)
                self.assertIn("Если запрещен сам вызов Claude, останови его", installed)
                self.assertIn("независимого публичного источника", installed)
                self.assertIn("Не передавай отклоненные данные даже частями или в пересказе", installed)
                self.assertIn("Не спрашивай повторно о вызове", installed)
                self.assertIn("до явной смены режима пользователем", installed)
                self.assertIn("в BLOCKED и при ошибке проверки ничего не передавай", installed)
                self.assertIn("Исключи секреты, ключи, токены, файлы `.env`", installed)
                self.assertIn("без доступа к оригиналу", installed)
                self.assertNotIn("Если пользователь уже разрешил передачу", installed)
                self.assertEqual(installed.count("<!-- codex-delegation-kit:start -->"), 1)
                self.assertIn("не запускай Claude CLI/helper, auth/status, GUI, браузер", installed)
                self.assertIn("подтверди новый режим", installed)
                self.assertIn("Можно использовать Claude", installed)
                hooks = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(hooks["OtherEvent"], hook_settings["hooks"]["OtherEvent"])
                self.assertEqual(hooks["SessionStart"][0], hook_settings["hooks"]["SessionStart"][0])
                self.assertTrue(any(str(ROOT / "tools/claude-policy.py") in entry["hooks"][0]["command"] for entry in hooks["SessionStart"][1:]))
                groups = hooks["SessionStart"]
                own_group = next(group for group in groups if any(str(ROOT / "tools/claude-policy.py") in h.get("command", "") for h in group["hooks"]))
                own_group["hooks"].append({"type": "command", "command": "keep sibling"})
                (config / "hooks.json").write_text(json.dumps({"hooks": hooks}))
                self.assertTrue(installed.startswith(original))
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text(), installed)
                hooks_after = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(sum(str(ROOT / "tools/claude-policy.py") in item.get("command", "") for group in hooks_after["SessionStart"] for item in group.get("hooks", [])), 1)
                self.assertTrue(any(item.get("command") == "keep sibling" for group in hooks_after["SessionStart"] for item in group.get("hooks", [])))
                subprocess.run(cmd + ["--disable"], env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text().strip(), original.strip())
                disabled_hooks = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(disabled_hooks["OtherEvent"], hook_settings["hooks"]["OtherEvent"])
                self.assertEqual(disabled_hooks["SessionStart"][0], hook_settings["hooks"]["SessionStart"][0])
                self.assertTrue(any(item.get("command") == "keep sibling" for group in disabled_hooks["SessionStart"] for item in group.get("hooks", [])))
                if active != base.name:
                    self.assertEqual(base.read_text(), "Original base instructions.\n")
                self.assertFalse((config / "claude").exists())

    def test_codex_setup_can_initialize_shared_policy_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            home.mkdir()
            env = dict(os.environ, CODEX_HOME=directory, HOME=str(home))
            subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex", "--claude-policy", "blocked"], env=env, check=True, capture_output=True)
            policy = json.loads((home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())
            self.assertEqual(policy["policy"], "blocked")
            subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex"], env=env, check=True, capture_output=True)
            self.assertEqual(json.loads((home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())["policy"], "blocked")

    def test_standing_permission_follows_user_across_projects_until_revoked(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            fake = home / "claude"
            fake.write_text("#!" + sys.executable + "\nimport sys\nprint(sys.stdin.read())\n")
            fake.chmod(0o700)
            env = dict(os.environ, HOME=directory, PATH=directory)
            policy = [sys.executable, str(ROOT / "tools/claude-policy.py")]
            setup = [sys.executable, str(ROOT / "scripts/setup.py"), "--codex"]
            consult = ["/bin/bash", str(ROOT / "tools/claude-consult.sh"), "--read-project"]
            projects = [home / "first", home / "second"]
            for project in projects:
                project.mkdir()
            subprocess.run(policy + ["allowed"], env=env, check=True, capture_output=True)
            for project in projects:
                config = project / "codex"
                local = dict(env, CODEX_HOME=str(config))
                subprocess.run(setup, env=local, check=True, capture_output=True)
                self.assertIn("постоянное разрешение", (config / "AGENTS.md").read_text())
                run = subprocess.run(consult, cwd=project, env=local, input="fixture",
                                     text=True, capture_output=True, check=True)
                self.assertEqual(run.stdout.strip(), "fixture")
            for mode in ("blocked", "ask"):
                subprocess.run(policy + [mode], env=env, check=True, capture_output=True)
                for project in projects:
                    local = dict(env, CODEX_HOME=str(project / "codex"))
                    run = subprocess.run(consult, cwd=project, env=local, input="fixture",
                                         text=True, capture_output=True)
                    self.assertEqual(run.returncode, 77)
                    self.assertEqual(run.stdout, "")

    def test_malformed_hook_configuration_is_preserved_and_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            original = '{"hooks":{"PreToolUse":"keep this malformed value"}}'
            (home / "hooks.json").write_text(original)
            agents = home / "AGENTS.md"
            agents.write_text("unchanged\n")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex"], env=dict(os.environ, CODEX_HOME=directory, HOME=directory), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((home / "hooks.json").read_text(), original)
            self.assertEqual(agents.read_text(), "unchanged\n")

    def test_disable_cannot_change_policy_in_same_command(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "AGENTS.md").write_text("existing\n")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex", "--disable", "--claude-policy", "allowed"], env=dict(os.environ, CODEX_HOME=directory, HOME=directory), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((home / "AGENTS.md").read_text(), "existing\n")

    def test_one_cli_call_without_gui_even_on_auth_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            fake = work / "claude"
            fake.write_text("#!" + sys.executable + "\n"
                            "import json, os, sys\n"
                            "print(json.dumps([sys.argv[1:], sys.stdin.read(), os.environ.get('CODEX_KIT_IN_CONSULT')]))\n"
                            "sys.exit(int(os.environ['STATUS']))\n")
            fake.chmod(0o700)
            Path(work / "home").mkdir()
            subprocess.run([sys.executable, str(ROOT / "tools/claude-policy.py"), "allowed"], env=dict(os.environ, HOME=str(work / "home")), check=True, capture_output=True)
            cases = [
                (0, [], "", "claude-opus-5-5", "xhigh"),
                (1, [], "", "claude-opus-5-5", "xhigh"),
                (0, ["--read-project"], "Read", "claude-opus-5-5", "xhigh"),
                (0, ["--model", "claude-sonnet-5-5"], "", "claude-sonnet-5-5", "xhigh"),
                (0, ["--effort", "high"], "", "claude-opus-5-5", "high"),
                (0, ["--effort", "medium"], "", "claude-opus-5-5", "medium"),
                (0, ["--effort", "low", "--read-project", "--model", "sonnet"], "Read", "sonnet", "low"),
            ]
            env = dict(os.environ, HOME=str(work / "home"), PATH=directory, STATUS="0")
            for status, options, tools, model, effort in cases:
                cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                run = subprocess.run(cmd, env=dict(env, STATUS=str(status)), input="Only this brief.", text=True, capture_output=True)
                self.assertEqual(run.returncode, status, run.stderr)
                args, brief, in_consult = json.loads(run.stdout)
                self.assertEqual(in_consult, "1")
                self.assertEqual(brief, "Only this brief.")
                self.assertIn("--print", args)
                self.assertIn("--safe-mode", args)
                self.assertIn("--restricted", args)
                role = args[args.index("--append-system-prompt") + 1]
                self.assertIn("проектировщик и дизайнер", role)
                self.assertIn("план реализации", role)
                self.assertIn("--strict-mcp-config", args)
                self.assertEqual(args[args.index("--tools") + 1], tools)
                self.assertEqual(args[args.index("--model") + 1], model)
                self.assertEqual(args[args.index("--effort") + 1], effort)

            nested = subprocess.run(["/bin/bash", str(ROOT / "tools/claude-consult.sh")],
                                    env=dict(env, CODEX_KIT_IN_CONSULT="1"), input="nested",
                                    text=True, capture_output=True)
            self.assertEqual(nested.returncode, 77)
            self.assertEqual(nested.stdout, "")
            self.assertIn("Nested", nested.stderr)

            policy = [sys.executable, str(ROOT / "tools/claude-policy.py")]
            subprocess.run(policy + ["economy"], env=env, check=True, capture_output=True)
            for options, expected in (([], "high"), (["--effort", "medium"], "medium")):
                cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                run = subprocess.run(cmd, env=env, input="Only this brief.", text=True,
                                     capture_output=True, check=True)
                args, brief, _ = json.loads(run.stdout)
                self.assertEqual(args[args.index("--effort") + 1], expected)
                self.assertIn("ключевом решении", args[args.index("--append-system-prompt") + 1])
                self.assertEqual(brief, "Only this brief.")

            for options in [["--model"], ["--effort", "bogus"], ["--effort", "--read-project"], ["--tools", "Bash"]]:
                with self.subTest(options=options):
                    cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                    run = subprocess.run(cmd, env=env, input="Only this brief.", text=True, capture_output=True)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertEqual(run.stdout, "")
                    self.assertIn("Usage:", run.stderr)

            subprocess.run(policy + ["antigravity"], env=env, check=True, capture_output=True)
            run = subprocess.run(["/bin/bash", str(ROOT / "tools/claude-consult.sh")],
                                 env=env, input="unused", text=True, capture_output=True)
            self.assertEqual(run.returncode, 77)
            self.assertEqual(run.stdout, "")
