#!/usr/bin/env python3
"""One explicitly requested text exchange through Google's Antigravity CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DEFAULT_MODEL = "gemini-4-neon-medium"
OPUS_HIGH = "claude-opus-5-5-high"
POLICY = Path(__file__).resolve().with_name("claude-policy.py")


def stop(message, code=1):
    print("Antigravity: " + message, file=sys.stderr)
    raise SystemExit(code)


def require_mode():
    mode = subprocess.run(["/usr/bin/python3", "-I", str(POLICY), "route"],
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    if mode.returncode or mode.stdout.strip() != b"antigravity":
        stop("режим Antigravity не включен или его не удалось проверить.", 77)


def failure(text):
    # No raw stderr, prompts, tool events or account information in diagnostics.
    text = text.lower()
    if any(x in text for x in ("429", "rate limit", "resource_exhausted", "quota")):
        return "достигнут лимит запросов."
    if any(x in text for x in ("403", "permission denied", "forbidden", "permission_denied")):
        return "недостаточно прав."
    if any(x in text for x in ("401", "unauthenticated", "not logged in", "not signed in")):
        return "вход не подтвержден. Проверьте agy login --status."
    if any(x in text for x in ("invalid model", "unknown model", "model not found")):
        return "модель недоступна. Сверьте agy models."
    if any(x in text for x in ("timeout", "timed out", "deadline exceeded", "network", "dial tcp", "unavailable", "no such host")):
        return "сбой сети или сервиса."
    return "CLI не завершил запрос. Проверьте версию и состояние agy."


def response(run, model):
    try:
        events = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
        if not events or not all(isinstance(e, dict) for e in events):
            raise ValueError
        init = events[0].get("init", {})
        result = events[-1].get("result", {})
        if not isinstance(init, dict) or not isinstance(result, dict):
            raise ValueError
    except ValueError:
        if run.returncode:
            stop(failure(run.stderr))
        stop("CLI вернул пустой или некорректный поток JSON.")
    if run.returncode or result.get("status") in ("ERROR", "CANCELED", "INTERRUPTED"):
        stop(failure(run.stderr + " " + str(result.get("error", ""))))
    if (events[0].get("event") != "init" or events[-1].get("event") != "result"
            or result.get("status") != "SUCCESS" or result.get("error")):
        stop("нет подтверждения успешного ответа.")
    if init.get("model") != model or init.get("permission_mode") != "strict":
        stop("CLI не подтвердил выбранную модель и строгий режим доступа.")
    for event in events[1:-1]:
        step = event.get("step_update")
        if event.get("event") != "step_update" or not isinstance(step, dict):
            stop("неожиданное событие CLI.")
        if step.get("step_type") == "tool" or step.get("tool_info") or step.get("subagent_info"):
            stop("текстовый запрос потребовал инструмент или другого агента.")
    answer = result.get("response")
    if not isinstance(answer, str) or not answer.strip():
        stop("пустой ответ.")
    return answer


def main():
    args = sys.argv[1:]
    if args and args != ["--model", OPUS_HIGH]:
        stop("допустим только явный выбор --model " + OPUS_HIGH + ".", 2)
    model = OPUS_HIGH if args else DEFAULT_MODEL
    if sys.stdin.isatty():
        stop("ожидается только текст поручения через stdin.", 2)
    if os.environ.get("CODEX_KIT_IN_CONSULT") == "1":
        stop("вложенный вызов запрещен.", 77)
    require_mode()
    agy = Path.home() / ".local/bin/agy"
    if not agy.is_file() or not os.access(agy, os.X_OK):
        stop("не найден исполняемый файл ~/.local/bin/agy.", 127)
    brief = sys.stdin.read()
    if not brief.strip():
        stop("пустое поручение.", 2)
    # A single JSON message avoids argv exposure and extra turns on multiline input.
    prompt = "Ответь только текстом. Не используй инструменты, файлы и других агентов.\n\n" + brief
    payload = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
    command = [str(agy), "--no-server", "--sandbox", "--disable-slash-commands",
               "--settings", '{"toolPermission":"strict"}', "--model", model,
               "--print-timeout", "3m", "--input-format", "stream-json",
               "--output-format", "stream-json"]
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TMPDIR")
           if k in os.environ}
    env["CODEX_KIT_IN_CONSULT"] = "1"
    with tempfile.TemporaryDirectory(prefix="agy-text-") as directory:
        options = dict(cwd=directory, env=env, encoding="utf-8", capture_output=True)
        login = subprocess.run([str(agy), "login", "--status"], stdin=subprocess.DEVNULL,
                               timeout=20, **options)
        if login.returncode:
            diagnostic = failure(login.stderr + login.stdout)
            if login.returncode == 1 and diagnostic.startswith("CLI "):
                diagnostic = "вход не подтвержден. Проверьте agy login --status."
            stop(diagnostic)
        require_mode()
        run = subprocess.run(command, input=payload, timeout=200, **options)
    print(response(run, model))


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired:
        stop("истекло время ожидания. Автоматического повтора нет.")
    except (OSError, UnicodeError) as exc:
        stop("ошибка запуска или обмена данными (" + type(exc).__name__ + ").")
