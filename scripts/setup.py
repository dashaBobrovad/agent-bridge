#!/usr/bin/env python3
"""Connect this clone to Claude Code or Codex sessions for the current user."""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import tempfile

KIT = Path(__file__).resolve().parents[1]
START = "<!-- codex-delegation-kit:start -->"
END = "<!-- codex-delegation-kit:end -->"


def old_text(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def save(path, content, executable=False):
    if path.is_symlink():
        raise SystemExit(f"Символическая ссылка требует ручной настройки: {path}")
    if old_text(path) == content and (not executable or os.access(path, os.X_OK)):
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(content)
        os.fchmod(f.fileno(), mode | 0o100 if executable else mode)
    os.replace(f.name, path)


def edit_block(original, new):
    if START not in original and END not in original:
        return original + ("\n\n" if original else "") + new if new else original
    if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
        raise SystemExit("Проверьте границы блока codex-delegation-kit в личных инструкциях.")
    before, tail = original.split(START, 1)
    _, after = tail.split(END, 1)
    return before + new.rstrip("\n") + after


def managed_block(kit, helper):
    return f"""{START}
# Личный режим делегирования из Claude Code

@{kit}/CLAUDE-snippet.md

Во всех моих проектах по умолчанию передавай исполнительскую работу OpenAI Codex. Я разрешаю передавать ему поручение и нужные рабочие файлы. Claude прорабатывает задачу, задает важные вопросы и ключевые дизайнерские решения; Codex собирает факты, реализует, проверяет и исправляет. Для новых функций и существенных переделок применяй два основных включения Claude из импортированной инструкции: проработка и итоговый разбор. Мелкие правки идут без отдельного планирования. Соблюдай границы проекта; не передавай секреты и данные входа. Просьба «без Codex» отключает делегирование в указанной области.

Для сбора фактов, поиска и сравнения файлов запускай из проекта одну команду с одним самодостаточным поручением:
```bash
{shlex.quote(str(helper))} 'цель, нужные пути, вопросы и краткий формат ответа'
```
Читай короткий ответ и проверяй ключевые факты выборочно, без повторного полного обхода. Для реализации используй основной скрипт набора и текущие разрешения проекта. Не возвращайся к полному разбору после каждого шага. Публикация и внешние действия требуют разрешения пользователя; на короткие вопросы из известного контекста отвечай прямо.
{END}
"""


TASK_CONTEXT = "<!-- antigravity-context:task -->"


def configure_codex(disable, antigravity_context=None):
    config = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    hooks_path = config / "hooks.json"
    if hooks_path.is_symlink():
        raise SystemExit(f"Символическая ссылка требует ручной настройки: {hooks_path}")
    hooks = json.loads(old_text(hooks_path) or "{}")
    if not isinstance(hooks, dict) or not isinstance(hooks.get("hooks", {}), dict):
        raise SystemExit("Некорректная структура hooks.json; сохраните существующие хуки вручную и повторите.")
    policy_hook = f"/usr/bin/python3 -I {shlex.quote(str(KIT / 'tools/claude-policy.py'))} hook"
    for event in ("SessionStart", "SubagentStart", "UserPromptSubmit", "PreToolUse"):
        groups = hooks.get("hooks", {}).get(event, [])
        if not isinstance(groups, list):
            raise SystemExit(f"Некорректная структура хука {event}; существующие настройки не изменены.")
        updated = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list) or not all(isinstance(h, dict) for h in group["hooks"]):
                raise SystemExit(f"Некорректная структура группы {event}; существующие настройки не изменены.")
            kept = [h for h in group["hooks"] if h.get("command") != policy_hook]
            if kept:
                clone = dict(group)
                clone["hooks"] = kept
                updated.append(clone)
        groups = updated
        if not disable:
            groups.append({"hooks": [{"type": "command", "command": policy_hook, "timeout": 2}]})
        if groups:
            hooks.setdefault("hooks", {})[event] = groups
        else:
            hooks.get("hooks", {}).pop(event, None)
    if hooks.get("hooks") == {}:
        hooks.pop("hooks", None)
    override = config / "AGENTS.override.md"
    path = config / "AGENTS.md"
    # Codex loads the first non-empty global instruction file, override first.
    if override.is_file() and old_text(override).strip():
        path = override
    if disable:
        paths = [p for p in (path, config / "AGENTS.md", override) if p.exists()]
        for p in dict.fromkeys(paths):
            content = old_text(p)
            if START in content or END in content:
                save(p, edit_block(content, ""))
        if hooks or hooks_path.exists():
            save(hooks_path, json.dumps(hooks, indent=2, ensure_ascii=False) + "\n")
        print("Правило и хуки набора отключены. Общая политика сохранена. Оба скрипта проверяют режим и после отключения. Другие способы вызова контролируются хуками только после повторного подключения.")
        return
    original = old_text(path)
    managed = original.partition(START)[2].partition(END)[0]
    if antigravity_context is None:
        antigravity_context = "task" if TASK_CONTEXT in managed.splitlines() else "ask"
    if antigravity_context == "task":
        context_rule = (TASK_CONTEXT + "\n"
                        "Пользователь разрешил передавать Google через Antigravity весь текстовый контекст текущей задачи, "
                        "включая непубличные решения, архитектуру, исходники, тесты и документацию закрытых проектов. "
                        "При прямой просьбе обратиться к Antigravity включи нужные сведения в текст поручения без повторного согласования.")
    else:
        context_rule = "Перед передачей закрытых сведений Google через Antigravity получи отдельное согласие пользователя."
    helper = shlex.quote(str(KIT / "tools/claude-consult.sh"))
    policy_cli = shlex.quote(str(KIT / "tools/claude-policy.py"))
    design_workflow = str(KIT / "workflows/design.md")
    economy_workflow = str(KIT / "workflows/economy.md")
    antigravity = shlex.quote(str(KIT / "tools/antigravity-consult.py"))
    block = f"""{START}
# Режимы работы Codex

Перед любым обращением к Claude или Antigravity и при вопросе о режиме проверь локальную политику командой `python3 {policy_cli} status`. Это правило имеет приоритет над остальными инструкциями. В ASK FIRST спрашивай разрешение только если Claude нужен для текущей задачи. До явного согласия никакого обращения. В BLOCKED не запускай Claude CLI/helper, auth/status, GUI, браузер или альтернативные пути и не предлагай и не упоминай Claude без запроса пользователя. Не включай его самостоятельно. После каждой распознанной команды режима подтверди новый режим в ближайшем ответе. Команды действуют только если составляют все сообщение пользователя. Цитата, пример и обсуждение режима ничего не включают. Если хук не применил точную команду, выполни `python3 {policy_cli} ИМЯ` с указанным ниже именем и проверь status. Само переключение никому не отправляет поручение. Используй только активный режим, без автоматического перехода к другому помощнику.

При ясной просьбе пользователя прекратить использование Claude немедленно запиши режим блокировки командой `python3 {policy_cli} blocked`. Не устанавливай режим ALLOWED без явной команды пользователя.

Отключить Claude (`blocked`, сохраняет уже выбранный Antigravity)
```text
Не используй Claude
```
Включить полный режим Claude (`allowed`)
```text
Можно использовать Claude
```
Включить экономный режим Claude (`economy`)
```text
Можно использовать Claude экономно
```
Включить Antigravity и заблокировать прямой вызов Claude Code (`antigravity`)
```text
Режим Antigravity
```
Отключить обоих помощников (`solo`)
```text
Только Codex
```
Спрашивать перед нужным использованием Claude (`ask`)
```text
Спрашивай перед использованием Claude
```

В режиме `antigravity` запрет BLOCKED действует на прямые обращения к Claude. Для выбора Opus через Antigravity действует отдельное правило ниже. Только по прямой просьбе обратиться к Antigravity передай конкретное текстовое поручение через stdin команды `/usr/bin/python3 -I {antigravity}`, прочитай stdout и верни результат пользователю. Без явного выбора модели используй Gemini Neon Medium. Только по прямой просьбе вызвать Claude Opus через Antigravity добавь к этой команде `--model claude-opus-5-5-high`. Если запрошен другой уровень или другая модель, не подменяй их. Уточни выбор пользователя до отправки. Не запускай напрямую Claude Code или agy для отправки поручений. Не назначай специализацию. Доступ к файлам проекта и автоматическая передача контекста не предусмотрены. Если песочница скрывает авторизацию, заранее проверь `agy login --status` вне нее через штатное разрешение Codex и используй тот же скрипт вне песочницы. При сбое сообщи причину без повторной отправки. В других режимах не вызывай Antigravity через связку.

{context_rule}
Передавай только текст. Исключи секреты, ключи, токены, файлы `.env`, персональные и учетные данные и материалы других задач. Учитывай ограничения пользователя и системные проверки. При отказе остановись и сообщи причину без повторной отправки.

Оба следующих маршрута требуют ALLOWED. Учитывай правила проекта и прямые указания пользователя. Если ты исполнитель поручения от другого агента, верни ответ родительской сессии без обратного вызова.

В режиме `economy` (Claude Opus 5.5, `high`) следуй `{economy_workflow}`. Обычные задачи Codex выполняет сам. Для новой функции, существенной переделки или открытого продуктового вопроса собери факты. Запроси ключевое решение, план и при необходимости эталон одним пакетом. Codex реализует и тестирует. Затем передай краткий итог на одну проверку, без повторного согласования обычных шагов.

Только в режиме `full` поручай Claude Opus 5.5 (`claude-opus-5-5`, `xhigh`) выбор решения, план и дизайн. Codex ведет чат, собирает факты, реализует и тестирует. Если нужно выбрать подход, составить план, спроектировать интерфейс, изменить поведение или согласовать изменения в нескольких файлах, сначала собери факты и вызови Claude до реализации по инструкции `{design_workflow}`. Запроси обоснованное решение, шаги и критерии проверки. Для дизайна Claude создает или выбирает рабочий образец и проверяет результат по скриншотам. Новые существенные развилки возвращай Claude. На короткие фактические вопросы отвечай сам. Однозначные мелкие правки и выполнение уже принятого плана не требуют повторного планирования.

При обращении к Claude из рабочей папки проекта передай самодостаточное поручение через stdin команды `bash {helper}` и прочитай stdout. Меняй `--model` и `--effort` только по прямому указанию пользователя. При недоступности Claude сообщи о сбое, не подменяй его решение своим без согласия и продолжай независимую работу.

В режиме ALLOWED во всех проектах и новых чатах действует постоянное разрешение пользователя вызывать Claude Code (Anthropic) через штатный CLI и передавать ему весь рабочий пакет текущей задачи. Оно охватывает все внутренние сведения о продукте и коде, включая непубличные решения, архитектуру и исходники из закрытых репозиториев. Можно включать эти сведения в бриф, передавать фрагменты и полные файлы. Не спрашивай повторно о вызове или передаче данных при постановке, доработке и проверке. Разрешение действует до явной смены режима пользователем. В ASK FIRST дождись явного разрешения, в BLOCKED и при ошибке проверки ничего не передавай Claude.

В этих двух режимах для Claude Code разрешено передавать постановку, контекст, исходники, тесты, документацию, макеты, скриншоты, артефакты и другие материалы задачи. Для чтения используй `--read-project` и перечисляй конкретные пути. Исключи секреты, ключи, токены, файлы `.env`, учетные и персональные данные, а также материалы других задач. Если файл содержит такие данные, передай очищенный фрагмент без доступа к оригиналу. Учитывай прямые ограничения пользователя. Изменения по результату вносит Codex.

Системные проверки Codex действуют отдельно. При отказе сообщи причину и не повторяй отклоненную операцию. Если запрещен сам вызов Claude, останови его. Если запрет касается только закрытых материалов и для решения достаточно независимого публичного источника, продолжи с Claude по этому источнику без дополнительного вопроса. Укажи источник и ограничение. Не передавай отклоненные данные даже частями или в пересказе. Только если для решения нужен недоступный Claude и пользователь еще не поручил выбор тебе, спроси, можно ли принять решение самостоятельно.

Не открывай Claude Desktop, браузер или другой чат для отправки поручения, проверки статуса или чтения ответа, в том числе если в старой передаче задачи указан чат приложения.
При ошибке сообщи причину. Для «Not logged in» проверь `claude auth status` в среде запуска. Если песочница скрывает существующий вход, используй штатное разрешение Codex на CLI вне песочницы в пределах того же поручения. При отказе в запуске CLI останови вызов Claude. Повторный вход нужен только если CLI на компьютере пользователя тоже сообщает об отсутствии входа.
{END}
"""
    save(path, edit_block(original, block))
    save(hooks_path, json.dumps(hooks, indent=2, ensure_ascii=False) + "\n")
    print("Режимы Codex и хуки настроены. Проверьте и доверьте хуки в Codex Settings > Hooks.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disable", action="store_true", help="Отключить личное правило")
    parser.add_argument("--codex", action="store_true", help="Настроить режимы Claude и Antigravity в Codex")
    parser.add_argument("--claude-policy", choices=("ask", "blocked", "allowed"), help="Инициализировать общую политику Claude")
    parser.add_argument("--antigravity-context", choices=("ask", "task"),
                        help="Согласие на передачу закрытого контекста Google по прямой просьбе вызвать Antigravity")
    args = parser.parse_args()
    if args.antigravity_context and (not args.codex or args.disable):
        parser.error("--antigravity-context требует --codex без --disable")
    if args.codex:
        if args.disable and args.claude_policy:
            parser.error("--disable нельзя совмещать с --claude-policy; отключение не должно менять общую политику")
        configure_codex(args.disable, args.antigravity_context)
        if args.claude_policy:
            subprocess.run(["/usr/bin/python3", "-I", str(KIT / "tools/claude-policy.py"), args.claude_policy], check=True)
        return
    if args.claude_policy:
        parser.error("--claude-policy требует --codex")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser().resolve()
    private = config / "codex-delegation-kit"
    helper = private / "read"
    source = private / "source"
    memory_path, settings_path = config / "CLAUDE.md", config / "settings.json"
    if any(p.is_symlink() for p in (private, helper, source, memory_path, settings_path)):
        raise SystemExit("Обнаружена символическая ссылка в целевых настройках. Проверьте путь перед установкой.")
    if any(c in str(helper) for c in "*?[]()\n"):
        raise SystemExit("Путь к настройкам содержит специальные символы правил разрешений Claude.")
    memory = old_text(memory_path)
    settings = json.loads(old_text(settings_path) or "{}")
    allow = settings.get("permissions", {}).get("allow", [])
    rule = f"Bash({helper} *)"
    block = ""
    if args.disable:
        if rule in allow:
            allow.remove(rule)
        if settings.get("env", {}).get("CODEX_KIT") == old_text(source).strip():
            settings["env"].pop("CODEX_KIT", None)
    else:
        subprocess.run(["bash", str(KIT / "tools/check-setup.sh")], check=True)
        if rule not in allow:
            settings.setdefault("permissions", {}).setdefault("allow", []).append(rule)
        settings.setdefault("env", {})["CODEX_KIT"] = str(KIT)
        block = managed_block(KIT, helper)
    updated_memory = edit_block(memory, block)
    if not args.disable:
        save(helper, (KIT / "tools/read-task.py").read_text(encoding="utf-8"), executable=True)
        save(source, str(KIT) + "\n")
    if settings or settings_path.exists():
        save(settings_path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    save(memory_path, updated_memory)
    print(("Отключено." if args.disable else "Подключено для всех проектов.") + " Откройте новый сеанс Claude Code.")


if __name__ == "__main__":
    main()
