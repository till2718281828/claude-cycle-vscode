# -*- coding: utf-8 -*-
"""Сессия Claude Code → планы, над которыми она работала.

Источник — журнал сессии `~/.claude/projects/<папка>/<сессия>.jsonl`. План узнаётся по пути `…/Планы/<имя>.md`:
правка — Edit или Write файла плана, либо команда, которая его дописывает или кладёт в коммит; чтение само по себе
работой не считается, кроме сессии, где вызван скилл execute или verify (до первой галочки план только читают).

Папка, из которой идёт команда, по журналу не видна (`cd` внутри команды, смена папки по ходу), поэтому по пути берётся
только имя плана и, если она в пути есть, папка проекта; ключ «проект/план» даёт resolve() сверкой с планами на диске.
"""
import datetime as dt
import json
import os
import re
import shlex
import time
from pathlib import Path

VERSION = 10                # правила разбора изменились — поднять: указатель пересоберётся (версия и в имени файла)
GAP_MIN = 20                # пауза дольше — не работа (как в замере трудоёмкости)
SKILL_ROLE = {"execute": "выполнение", "verify": "проверка"}
COMMAND_RE = re.compile(r"<command-name>/?(?:cycle:)?(execute|verify)</command-name>")
PLAN_PATH_RE = re.compile(r"^(.*?)[\\/]?_Служебное[\\/]+Планы[\\/]+([^\\/]+)\.md$")
ANY_PLAN_RE = re.compile(r"""["']([^"'\n]*_Служебное[\\/]+Планы[\\/]+[^"'\\/\n]+\.md)["']|([^\s"';|&<>=]*_Служебное[\\/]+Планы[\\/]+[^\s"'\\/;|&<>]+\.md)""")
ASSIGN_RE = re.compile(r"""(?:^|[\s;&])(\w+)=(?:"([^"\n]*\.md)"|'([^'\n]*\.md)'|([^\s"';&|]+\.md))""")
COMMIT_RE = re.compile(r"""\bgit\b[^\n|;&]*\bcommit\b[^\n]*?\s-\w*m\s*["']([\w-]+(?:,\s*[\w-]+)*):""")
CHANNEL_RE = re.compile(r"^\s*<channel [^>]*>(.*?)(?:</channel>|$)", re.DOTALL)
TICK_RE = re.compile(r"- \[[xX]\] \*\*(?!СТОП)")
STOP_TICK_RE = re.compile(r"- \[[xX]\] \*\*(СТОП[^\n]*)")
GIT_WRITES = {"add", "mv", "commit", "rm"}
SHELL_WRITES = {"tee", "cp", "mv", "set-content", "add-content", "out-file", "copy-item", "move-item"}
WRITE_CALL_RE = re.compile(r"""open\([^)\n]*["'][wa]b?["']|write_text\(|writeFileSync\(""")


def norm(path: str):
    """Путь в одном виде для сравнения: полный путь Windows с любыми слэшами и `/c/…` Git Bash — одно и то же."""
    return re.sub(r"^/([a-z])/", r"\1:/", re.sub(r"[\\/]+", "/", path).lower())


def plan_ref(path: str, root: str):
    """(проект или None, имя плана) по пути файла плана; не план или полный путь вне папки проектов — None."""
    path = (path or "").strip()
    m = PLAN_PATH_RE.match(path)
    if not m or (re.match(r"[A-Za-z]:|[\\/]|~", path) and not norm(path).startswith(norm(root).rstrip("/") + "/")):
        return None
    proj = re.split(r"[\\/]+", m.group(1).rstrip("\\/"))[-1]
    return (proj if proj not in ("", ".", "..") else None), m.group(2)


def tokens(line: str):
    lex = shlex.shlex(line, posix=True, punctuation_chars=";&|<>")
    lex.whitespace_split, lex.escape, lex.commenters = True, "", ""
    try:
        return list(lex)
    except ValueError:                      # кавычка открыта в другой строке (heredoc, многострочный промт)
        return re.findall(r"""[;&|<>]+|[^\s;&|<>"']+""", line)


def written(segment):
    """Пути, которые меняет одна простая команда (список слов)."""
    out = [segment[i + 1] for i, t in enumerate(segment[:-1]) if t in (">", ">>")]
    words = [t for t in segment if t not in (">", ">>", "<")]
    cmd = words[0].lower() if words else ""
    if cmd == "git":
        args = words[1:]
        while args and args[0].startswith("-"):
            args = args[2:] if args[0] in ("-C", "-c") else args[1:]
        if args and args[0] in GIT_WRITES:
            out += args[1:]
    elif cmd == "sed" and any(t.startswith("-i") or t == "--in-place" for t in words):
        out += words[1:]
    elif cmd in SHELL_WRITES:
        out += words[-1:] if cmd in ("cp", "mv", "copy-item", "move-item") else words[1:]
    return out


def command_plans(command: str, root: str):
    """Планы, которые команда меняет: [(проект или None, имя или слаг)]. Коммит с меткой «<слаг>: …» — тоже работа."""
    command, paths = command or "", []
    for name, *values in ASSIGN_RE.findall(command):        # путь в переменной
        command = re.sub(r"\$\{?" + name + r"\b\}?", lambda m, v="".join(values): v, command)
    slugs = [w.strip() for head in COMMIT_RE.findall(command) for w in head.split(",")]
    for line in command.splitlines():
        if "Планы" not in line:
            continue
        segment = []
        for t in tokens(line) + [";"]:
            if t and set(t) <= set(";&|"):
                paths += written(segment)
                segment = []
            else:
                segment.append(t)
    if WRITE_CALL_RE.search(command):           # скрипт в heredoc или `python -c`
        paths += [a or b for a, b in ANY_PLAN_RE.findall(command)]
    return [r for r in (plan_ref(p, root) for p in paths) if r] + [(None, w) for w in slugs]


def prompt_text(row):
    """Текст промта пользователя или None: служебные вставки, результаты инструментов и команды — не промт."""
    c = row["message"].get("content") if isinstance(row.get("message"), dict) else None
    m = CHANNEL_RE.match(c) if isinstance(c, str) else None
    if m:                                       # промт из Telegram — isMeta, но это промт
        return m.group(1).strip() or None
    if row.get("isMeta") or row.get("isCompactSummary"):
        return None
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"
                     and not b.get("text", "").lstrip().startswith("<"))
    c = (c or "").strip()
    return None if not c or c.startswith("<") else c


SERVICE = ("<task-notification", "<local-command", "<system-reminder", "This session is being", "Another Claude session")


def is_reply(row):
    """Действие пользователя в журнале: промт (и картинкой, вставкой, командой, из Telegram) или ответ на форму вопросов."""
    if isinstance(row.get("toolUseResult"), dict) and "answers" in row["toolUseResult"]:
        return True
    c = row["message"].get("content") if isinstance(row.get("message"), dict) else None
    blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [b for b in c or [] if isinstance(b, dict)]
    text = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text").lstrip()
    if not blocks or text.startswith(SERVICE) or any(b.get("type") == "tool_result" for b in blocks):
        return False
    return not (row.get("isMeta") or row.get("isCompactSummary")) or bool(prompt_text(row))


def moment(ts: str):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def stamp(row):
    """Время строки журнала или "": нет, не строка, не время."""
    try:
        moment(row["timestamp"])
        return row["timestamp"]
    except (KeyError, AttributeError, ValueError):
        return ""


def touch(refs, ref, ts):
    """Отметка работы над планом: последнее время и дни по местному времени."""
    x = refs.setdefault(ref, {"at": "", "days": []})
    if ts:
        x["at"] = max(x["at"], ts)
        day = moment(ts).astimezone().date().isoformat()
        if day not in x["days"]:
            x["days"].append(day)


def scan(f: Path, root):
    """Разбор журнала: {cwd, cwds, start, end, minutes (активные), prompt, edits, reads: {(проект или None, имя плана): {at, days}},
    seq — подряд: ["s", роль] вызов скилла, ["e" | "r", проект, имя] правка и чтение плана,
    stops — закрытые СТОПы [минуты вашей работы, текст СТОПа]: паузы не дольше GAP_MIN перед вашими репликами от последней
    галочки до галочки СТОПа,
    step_minutes — активные минуты идущего шага: от последней галочки, коммита плана или вызова execute}."""
    root = str(root)
    prev, active = None, 0.0
    rec = {"cwd": None, "cwds": [], "start": None, "end": None, "prompt": None, "edits": {}, "reads": {}, "seq": [], "stops": [],
           "ctx": None, "title": None, "kind": "обычная"}
    titles = {}                             # последний заголовок каждого вида: custom-title сильнее ai-title
    seen = set()
    mine, replies = 0.0, 0                  # ваше время и реплики с последней галочки
    step = 0.0                              # активное время идущего шага

    def note(*event):
        if not rec["seq"] or rec["seq"][-1] != list(event):
            rec["seq"].append(list(event))

    with Path(f).open(encoding="utf-8", errors="replace") as h:
        for line in h:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or row.get("isSidechain"):
                continue
            if row.get("type") in TITLE_KEYS and isinstance(row.get(TITLE_KEYS[row["type"]]), str):
                titles[row["type"]] = row[TITLE_KEYS[row["type"]]].strip() or None
            if row.get("entrypoint") in SERVICE_ENTRYPOINTS:
                rec["kind"] = "служебная"
            if row.get("type") not in ("user", "assistant"):
                continue
            if row.get("uuid") and row["uuid"] in seen:
                continue
            seen.add(row.get("uuid"))
            if isinstance(row.get("cwd"), str) and row["cwd"]:
                rec["cwd"] = row["cwd"]
                if row["cwd"] not in rec["cwds"]:
                    rec["cwds"].append(row["cwd"])
            ts = stamp(row)
            if ts:
                rec["start"] = rec["start"] or ts
                rec["end"] = ts
                now = moment(ts)
                gap = (now - prev).total_seconds() / 60 if prev else 0
                gap = gap if 0 < gap <= GAP_MIN else 0
                active, step = active + gap, step + gap
                if prev and row["type"] == "user" and is_reply(row):
                    mine, replies = mine + gap, replies + 1
                prev = now
            msg = row.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            if row["type"] == "user":
                m = COMMAND_RE.search(content if isinstance(content, str) else "")
                if m:
                    note("s", SKILL_ROLE[m.group(1)])
                    step = 0.0
                rec["prompt"] = rec["prompt"] or prompt_text(row)
                if isinstance(content, str) and CHANNEL_RE.match(content):
                    rec["kind"] = "служебная"       # Telegram-бот: промт канала в любом месте журнала
                continue
            used = context_size(msg)
            if used:
                rec["ctx"] = {"токены": used, "время": ts or None, "модель": msg.get("model")}
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict) or b.get("type") != "tool_use" or not isinstance(b.get("input"), dict):
                    continue
                name, inp = b.get("name"), b["input"]
                if name == "Skill":
                    role = SKILL_ROLE.get(str(inp.get("skill", "")).split(":")[-1])
                    if role:
                        note("s", role)
                        step = 0.0
                elif name in ("Edit", "Write", "Read"):
                    ref = plan_ref(str(inp.get("file_path", "")), root)
                    if ref:
                        touch(rec["reads" if name == "Read" else "edits"], ref, ts)
                        new, old = (str(inp.get(k, "")) if name == "Edit" else "" for k in ("new_string", "old_string"))
                        closed = STOP_TICK_RE.findall(new)[len(STOP_TICK_RE.findall(old)):]
                        if closed and replies:
                            rec["stops"].append([round(mine, 1), closed[-1][:200]])
                        if closed or len(TICK_RE.findall(new)) > len(TICK_RE.findall(old)):
                            mine, replies, step = 0.0, 0, 0.0
                        note("r" if name == "Read" else "e", *ref)
                elif name in ("Bash", "PowerShell"):
                    step = 0.0 if COMMIT_RE.search(str(inp.get("command", ""))) else step
                    for ref in command_plans(str(inp.get("command", "")), root):
                        touch(rec["edits"], ref, ts)
                        note("e", *ref)
    rec["prompt"] = (rec["prompt"] or "")[:200] or None
    rec["title"] = titles.get("custom-title") or titles.get("ai-title")
    if any("telegram-бот" in c.lower() for c in rec["cwds"]):
        rec["kind"] = "служебная"
    rec["minutes"], rec["step_minutes"] = round(active), round(step)
    rec["bg_runs"] = bg_runs(f)          # история фоновых команд для срока на шкале
    return rec


TITLE_KEYS = {"custom-title": "customTitle", "ai-title": "aiTitle"}
SERVICE_ENTRYPOINTS = {"sdk-cli", "sdk-py", "sdk-ts"}


def context_size(msg):
    """Контекст ответа модели — сколько прочтёт следующий ход: input + чтение и запись кэша; 0 — служебный ответ
    (ошибка API, `<synthetic>`), такой не берётся."""
    u = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(u, dict):
        return 0
    return sum(v for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
               if isinstance(v := u.get(k), int))


def slug(name: str):
    """Метка коммитов плана: имя файла без даты."""
    return re.sub(r"^\d{4}-\d{2}-\d{2}-", "", name)


def finder(known, cwds=()):
    """Функция «ссылка (проект или None, имя или слаг) → ключ плана или None» по планам на диске (known — ключи
    «проект/план»). Проект в пути есть и план там есть — он; иначе по имени: единственный на диске или тот, чей проект
    встречается в папках сессии."""
    by_name = {}
    for k in known:
        name = k.split("/", 1)[1]
        for n in {name, slug(name)}:
            by_name.setdefault(n, []).append(k)
    parts = {p for c in cwds for p in re.split(r"[\\/]+", c)}

    def find(proj, name):
        same = by_name.get(name, [])
        hit = [k for k in same if k.split("/", 1)[0] == proj] or (same if len(same) == 1 else [])
        hit = hit or [k for k in same if k.split("/", 1)[0] in parts]
        return hit[0] if len(hit) == 1 else None
    return find


def skill_plans(seq, find):
    """{план: роль} — к какому плану относится вызов execute / verify: первый правленный после вызова и до следующего
    скилла; правок нет — последний прочитанный после вызова; нет и его — последний тронутый до вызова."""
    out, last = {}, None
    for i, ev in enumerate(seq):
        if ev[0] != "s":
            last = find(ev[1], ev[2]) or last
            continue
        edit = read = None
        for nxt in seq[i + 1:]:
            if nxt[0] == "s":
                break
            key = find(nxt[1], nxt[2])
            if key and nxt[0] == "e":
                edit = key
                break
            read = key or read
        key = edit or read or last
        if key and out.get(key) != "выполнение":
            out[key] = ev[1]
    return out


def plans_of(rec, known):
    """{план: {role, at, days}} — планы, над которыми сессия работала: правленные и те, для которых вызван execute
    или verify (до первой галочки план только читают)."""
    find = finder(known, rec["cwds"])
    roles, out = skill_plans(rec["seq"], find), {}
    for kind in ("edits", "reads"):
        for ref, seen in rec[kind].items():
            key = find(*ref)
            if key and (kind == "edits" or key in roles):
                x = out.setdefault(key, {"role": roles.get(key, "план"), "at": "", "days": []})
                x["at"], x["days"] = max(x["at"], seen["at"]), sorted({*x["days"], *seen["days"]})
    return out


def current_plan(rec, known):
    """План, над которым сессия работает сейчас: последний правленный, иначе — прочитанный под execute/verify."""
    p = plans_of(rec, known)
    return max(p, key=lambda k: p[k]["at"]) if p else None


# ── фоновые задачи сессии ─────────────────────────────────────────────────
TASK_ID_RE = re.compile(r"<task-id>([\w-]+)</task-id>")
BG_KIND = {"Agent": "агент", "Task": "агент", "Bash": "команда", "PowerShell": "команда", "Workflow": "workflow",
           "Monitor": "наблюдение"}
# Промежуточное событие Monitor — тоже <task-notification> с его id, но наблюдение идёт дальше: концом считается только
# уведомление со <status> (источник закончился, снят) или с истечением срока («Monitor expired»).
MONITOR_END_RE = re.compile(r"<status>|Monitor expired")
# Агент закончил ход, но ждёт свою фоновую работу: отчёта ещё нет, окончание придёт отдельным уведомлением.
# Только в <summary>: текст отчёта может цитировать эту фразу.
AGENT_WAITS_RE = re.compile(r"<summary>[^<]*is waiting on its own background work\s*</summary>")
TASK_BRANCH_RE = re.compile(r"""(?<!\w)задача[\\/]+([^\s"'`\\/;:|&<>(),]+)""")      # ветка задача/<слаг>, worktree задача/<проект>-<слаг>


SCRIPT_NAME_RE = re.compile(r"^[^=*?<>|&;\s]+\.(?:py|ps1)$")


def script_of(command: str):
    """(имя скрипта, аргументы) фоновой команды: первое слово `*.py`/`*.ps1`
    (не ключ вида `--include=*.py`) и слова после него до оператора оболочки (`|`, `;`, `&&`, `>`, `2>&1`). Границы слов —
    по кавычкам, как у оболочки; ключи после скрипта (`--dry-run`) — тоже аргументы. Ключ — слова по алфавиту через
    shlex.join: порядок таблиц не важен, а «A B» одним словом не совпадёт с A и B. Скрипта нет — (None, "")."""
    text = re.sub(r"\\\r?\n", " ", command or "")             # перенос строки «\» — одна команда
    text = re.sub(r"\r?\n", " ; ", text)                        # новая строка — новая команда
    text = re.sub(r"(?<!\S)\d+(?=[<>])", "", text)              # номер дескриптора вплотную к «>»: «2>&1»; «1664 > лог» — аргумент
    lex = shlex.shlex(text.replace("\\", "/"), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:                      # незакрытая кавычка
        return None, ""
    for i, w in enumerate(words):
        name = w.rsplit("/", 1)[-1]
        if SCRIPT_NAME_RE.match(name) and not w.startswith("-"):
            args = []
            for x in words[i + 1:]:
                if x and set(x) <= set("|&;<>()"):
                    break
                args.append(x)
            return name, shlex.join(sorted(args))
    return None, ""


def bg_scan(f: Path):
    """(запущенные {id: {id, kind, desc, since, command}}, концы {id: время уведомления | None — снята TaskStop}).
    Запуск — результат Agent со status async_launched (agentId), Bash/PowerShell с backgroundTaskId, Workflow и Monitor
    с taskId; конец — `<task-id>` в самом уведомлении (строка очереди или реплика, которая с него начинается; цитата
    в тексте — не конец; у Monitor — только уведомление о конце, не событие) или успешный TaskStop с её id."""
    calls, launched, ended = {}, {}, {}
    with open(f, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):       # битая строка журнала: число, список, null
                continue
            content = (row.get("message") or {}).get("content") if isinstance(row.get("message"), dict) else None
            text = row.get("content") if row.get("type") == "queue-operation" else content
            if isinstance(text, str) and text.lstrip().startswith("<task-notification>"):
                for tid in TASK_ID_RE.findall(text):
                    kind = launched.get(tid, {}).get("kind")
                    if kind == "наблюдение" and not MONITOR_END_RE.search(text) or kind == "агент" and AGENT_WAITS_RE.search(text):
                        continue
                    ended.setdefault(tid, row.get("timestamp"))
            if not isinstance(content, list):
                continue
            res = row.get("toolUseResult")
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    calls[b.get("id")] = (b.get("name"), inp)
                elif b.get("type") == "tool_result" and isinstance(res, dict):
                    name, inp = calls.get(b.get("tool_use_id"), (None, {}))
                    if name == "TaskStop" and inp.get("task_id") and not b.get("is_error"):
                        ended.setdefault(str(inp["task_id"]), None)
                    tid = (res.get("agentId") if res.get("status") == "async_launched" else None) \
                        or res.get("backgroundTaskId") or (res.get("taskId") or res.get("task_id") if name in ("Workflow", "Monitor") else None)
                    if tid and name in BG_KIND:
                        desc = res.get("description") or inp.get("description") or ""
                        launched[str(tid)] = {"id": str(tid), "kind": BG_KIND[name], "desc": desc, "since": row.get("timestamp"),
                                              "command": str(inp.get("command", "")), "prompt": str(inp.get("prompt", ""))}
    return launched, ended


def named_refs(text: str):
    """Планы, названные в команде или задании, по порядку: (проект или None, имя) из пути файла плана, (None, слаг или
    «проект-слаг») из ветки и worktree задачи. Путь к плану внутри worktree: папка — не проект, план найдётся по имени."""
    found = []
    for m in ANY_PLAN_RE.finditer(text or ""):
        p = PLAN_PATH_RE.match(m.group(1) or m.group(2))
        if p:
            found.append((m.start(), (re.split(r"[\\/]+", p.group(1).rstrip("\\/"))[-1] or None, p.group(2))))
    # точка конца предложения и диапазон «задача/x...HEAD» — не часть имени
    found += [(m.start(), (None, m.group(1).split("..")[0].rstrip("."))) for m in TASK_BRANCH_RE.finditer(text or "")]
    return list(dict.fromkeys(ref for _, ref in sorted(found, key=lambda x: x[0])))


def named_plan(refs, known, cwds, allowed):
    """Первый из названных планов, который есть в allowed (открытые планы); нет такого — None."""
    find, folders = finder(known, cwds), {}
    for k in known:
        proj, name = k.split("/", 1)
        folders.setdefault(f"{proj}-{slug(name)}", k)
    return next((k for ref in refs if (k := find(*ref) or folders.get(ref[1])) in allowed), None)


def pending_bg(f: Path):
    """Фоновые задачи, запущенные сессией и ещё без отчёта: [{id, kind, desc, since, script, args, plans}] по порядку
    запуска; plans — ссылки на планы из команды или задания агента (named_refs)."""
    launched, ended = bg_scan(f)
    out = []
    for k, x in launched.items():
        if k not in ended:
            command, prompt = x.pop("command"), x.pop("prompt")
            script, args = script_of(command) if x["kind"] == "команда" else (None, "")
            out.append({**x, "script": script, "args": args, "plans": named_refs(prompt if x["kind"] == "агент" else command)})
    return out


def bg_runs(f: Path):
    """Завершённые фоновые команды сессии [{script, args, minutes}]: от запуска до уведомления; снятые TaskStop —
    не прогон."""
    launched, ended = bg_scan(f)
    out = []
    for k, x in launched.items():
        script, args = script_of(x["command"]) if x["kind"] == "команда" else (None, "")
        if script and ended.get(k) and x["since"]:
            minutes = (moment(ended[k]) - moment(x["since"])).total_seconds() / 60
            if minutes >= 0:
                out.append({"script": script, "args": args, "minutes": round(minutes, 1)})
    return out


def versioned(file: Path):
    """Указатель с версией в имени: рабочая папка и установленный плагин разной версии не стирают указатели друг друга
    (иначе до выпуска каждая сборка перечитывает все журналы)."""
    return file.with_name(f"{file.stem}.v{VERSION}{file.suffix}")


# ── указатель «сессия → планы» ──────────────────────────────────────────────────────────────────────────────────
def pack(rec):
    """Запись для JSON: ключи-пары (проект, имя) — списком."""
    return {**rec, **{k: [[*ref, x["at"], x["days"]] for ref, x in rec[k].items()] for k in ("edits", "reads")}}


def unpack(row):
    return {**row, **{k: {(p, n): {"at": at, "days": days} for p, n, at, days in row[k]} for k in ("edits", "reads")}}


def load_index(file: Path, root):
    """Записи указателя; нет файла, битый, другой версии или корня — пусто: указатель собирается заново из журналов.
    Файл занят заменой из параллельной сборки — короткий повтор."""
    for attempt in range(5):
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
            return dict(d["сессии"]) if (d["версия"], d["корень"]) == (VERSION, str(root)) else {}
        except PermissionError:
            time.sleep(0.05)
        except (OSError, ValueError, KeyError, TypeError):
            break
    return {}


def save_index(file: Path, data):
    """Запись через временный файл; не вышло (занят другой сборкой, нет прав) — разбор уже есть, запишет следующая."""
    tmp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, file)
    except OSError:
        tmp.unlink(missing_ok=True)


def journals(logs: Path, scope=None):
    """Журналы сессий в папке logs; scope — только сессии, начатые в этой папке или её подпапках (имя папки журналов
    Claude Code — путь рабочей папки, где каждый символ, кроме латиницы и цифр, — «-»): общая папка журналов
    Claude Code не читается целиком."""
    if not logs.exists():
        return []
    prefix = re.sub(r"[^A-Za-z0-9]", "-", str(Path(scope).resolve())).casefold() if scope else ""
    return sorted(f for f in logs.glob("*/*.jsonl") if f.parent.name.casefold().startswith(prefix))


def index(logs: Path, file: Path, root, on_scan=lambda f: None, scope=None):
    """{сессия: запись scan()} по всем журналам. Неизменённый журнал (размер и время) второй раз не читается; изменённый
    читается целиком — shortcut: дочитывание хвоста дороже в поддержке, самый большой журнал читается около секунды.
    Папки с «Temp» в имени — служебные прогоны, как в замере трудоёмкости."""
    old, new, records, changed = (load_index(file, root) if file else {}), {}, {}, False
    for f in journals(logs, scope):
        if "Temp" in f.parent.name:
            continue
        try:
            st = f.stat()
            mark = [st.st_size, st.st_mtime_ns]
            row = old.get(f.stem)
            rec = None
            if isinstance(row, dict) and row.get("метка") == mark:
                try:
                    rec = unpack(row["запись"])
                    plans_of(rec, ())       # запись годна
                except (KeyError, TypeError, ValueError, AttributeError):
                    rec = None
            if rec is None:
                on_scan(f)
                rec = scan(f, root)
                row, changed = {"метка": mark, "запись": pack(rec)}, True
        except Exception:                   # один негодный журнал не отключает указатель
            continue
        new[f.stem], records[f.stem] = row, rec
    if file and (changed or set(new) != set(old)):
        save_index(file, {"версия": VERSION, "корень": str(root), "сессии": new})
    return records


def by_plan(records, known):
    """{план: [сессия]} — новые сверху: {sid, role, start, end, minutes, prompt, cwd, at, days}."""
    out = {}
    for sid, rec in records.items():
        if not rec["start"]:
            continue
        for key, x in plans_of(rec, known).items():
            out.setdefault(key, []).append({"sid": sid, "role": x["role"], "start": rec["start"], "end": rec["end"],
                                            "minutes": rec["minutes"], "prompt": rec["prompt"],
                                            "cwd": rec["cwds"][0] if rec["cwds"] else None, "at": x["at"], "days": x["days"]})
    for rows in out.values():
        rows.sort(key=lambda s: s["at"], reverse=True)
    return out
