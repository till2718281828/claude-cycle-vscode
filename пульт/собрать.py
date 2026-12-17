# -*- coding: utf-8 -*-
"""Собирает данные «Монитора проектов» вкладки «Цикл-Про».

Пишет в папку --out два файла: пульт-данные.json по контракту v2 (комментарий в начале пульт/пульт.js) — их
показывает вкладка; пульт.html — монитор для браузера (шаблон.html + пульт.css + пульт.js + данные).
Причины, полосы, прогноз, здоровье и счётчики считаются только здесь, рендерер их показывает.

Источник данных — только файлы: шапки и шаги планов, таблица бэклога, git, сигналы автоматов проекта
(`_Служебное/сигналы.json`, `_Служебное/<автомат>/сигналы.json`), команды (`пульт/команды.json`,
`<проект>/_Служебное/команды.json`), журналы сессий Claude Code (`~/.claude/projects` или `$CLAUDE_CONFIG_DIR/projects`):
активность по дням, сессии планов и фоновые задачи; файлы-отметки начала ответа (настройка «живые.старты»), файлы
периодов проектов из настройки «конвейеры», файл состояния сервера из настройки «сервер». В папке --out монитор держит
своё состояние: кэш дат ожидания (`ждёт-с.json`), указатель сессий планов (`сессии-планов-v<N>.json`) и недельную
историю долга (`долг-недели.json`). Битый файл проекта монитор не роняет: он попадает в «ошибки данных».

Соглашение сигналов: автомат проекта сам пишет `<проект>/_Служебное/сигналы.json` — список
`[{"текст", "уровень": ok|warn|crit, "дата"}]`. Монитор показывает warn и crit; ok и пустой список — тишина.

Демо (--demo или папка проектов — встроенная demo/): «сегодня», коммиты, сессии, даты движения планов и
«незакоммичено» берутся из `_активность.json`, а настройки — из `_настройки.json` рядом (в демо нет .git).

    python собрать.py --root ПАПКА --out ПАПКА_ВЫВОДА [--config НАСТРОЙКИ.json] [--commands КОМАНДЫ.json]
                      [--demo] [--today ГГГГ-ММ-ДД] [--json] [--quiet]
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))      # модули рядом; `python -I` папку скрипта в путь не кладёт
import прогноз  # noqa: E402
import сессии_планов  # noqa: E402
import сессии_панели  # noqa: E402

OPEN_STATUSES = {"черновик", "утверждён", "в работе", "ждёт вас", "отложен"}
ATTENTION = ("crit", "wait", "ready", "warn")          # причины «Нужно вам» в порядке показа
DEMO_FILE, DEMO_SETTINGS = "_активность.json", "_настройки.json"
LIVE_HINT = "отслеживаются только фоновые задачи: идущий ответ виден с файлами-отметками (README, «Идёт ответ»)"


# ── чтение файлов проекта ──────────────────────────────────────────────────────────────────────────────────────
def read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def load_json(f: Path):
    """JSON файла или None: файла нет или он битый."""
    try:
        return json.loads(f.read_text(encoding="utf-8-sig")) if f and f.exists() else None
    except Exception:
        return None


def is_demo(root: Path, flag=False):
    """Демо — по ключу --demo или если папка проектов — встроенная demo/; файл _активность.json в чужой папке
    демо не включает."""
    return bool(flag) or root.resolve() == (HERE.parent / "demo").resolve()


def load_config(root: Path, config, demo=False):
    """Пороги по умолчанию (пороги.json) поверх — настройки демо или пользователя (--config)."""
    th = json.loads(read(HERE / "пороги.json"))
    if config:
        over = load_json(Path(config))
        if not isinstance(over, dict):
            raise SystemExit(f"Настройки монитора не прочитаны: {config}")
    else:
        over = load_json(root / DEMO_SETTINGS) if demo else None
    if isinstance(over, dict):
        th.update(over)
    return th


def inside(proj: Path, rel: str):
    """Путь из блока «Цикл» или настроек — только внутри папки проекта; «..» наружу — None."""
    p = (proj / rel).resolve()
    return p if p == proj.resolve() or proj.resolve() in p.parents else None


def data_error(errors, kind, p, f, text):
    errors.append({"kind": kind, "p": p, "file": str(f), "text": text})


def guarded(errors, p, f, what, fn, default):
    """Вызов fn(); сбой на чужом файле — ошибка данных «сбой» и значение default, сборка идёт дальше."""
    try:
        return fn()
    except Exception as e:
        data_error(errors, "сбой", p, f, f"{what}: {type(e).__name__} {e}"[:200])
        return default


def cycle_config(proj: Path):
    md = proj / "CLAUDE.md"
    if not md.exists():
        return None
    m = re.search(r"(?ms)^##\s+Цикл\s*$.*?```ya?ml\s*\n(.*?)```", read(md))
    if not m:
        return None
    cfg = {}
    for line in m.group(1).splitlines():
        line = re.sub(r"\s+#.*$", "", line).strip()
        mm = re.match(r"^([^:#]+):\s*(.*)$", line)
        if mm and mm.group(2).strip() and not re.match(r"^\{.*\}$", mm.group(2).strip()):
            cfg[mm.group(1).strip()] = mm.group(2).strip()
    return cfg


def front_matter(text: str) -> dict:
    m = re.match(r"(?s)\A---\s*\n(.*?)\n---", text)
    fm = {}
    if m:
        for line in m.group(1).splitlines():
            mm = re.match(r"^([^:]+):\s*(.*)$", line)
            if mm:
                fm[mm.group(1).strip()] = mm.group(2).strip()
    return fm


def date_or_none(s):
    try:
        return dt.date.fromisoformat(str(s).strip()[:10])
    except Exception:
        return None


def period_info(proj: Path, cfg: dict):
    """Период проекта A и сколько ожидаемых выгрузок на месте."""
    if not cfg or cfg.get("профиль") != "A" or not cfg.get("выгрузки"):
        return None
    period = None
    if cfg.get("период_файл") and (proj / cfg["период_файл"]).exists():
        period = read(proj / cfg["период_файл"]).strip()
    if not period:
        base = proj / cfg["выгрузки"].split("{период}")[0]
        if base.exists():
            ps = sorted(p.name for p in base.iterdir() if p.is_dir() and re.match(r"^\d{4}-\d{2}$", p.name))
            period = ps[-1] if ps else None
    if not period:
        return None
    src = proj / cfg["выгрузки"].replace("{период}", period)
    exp = [x.strip() for x in cfg.get("ожидаемые", "").split(",") if x.strip()]
    have = sum(1 for x in exp if any(src.glob(x))) if src.exists() else 0
    return {"period": period, "have": have, "need": len(exp)}


def signals(proj: Path):
    """Сигналы автоматов проекта; битый или чужой формат — пусто, пульт из-за них не падает.

    Каждый автомат пишет свой файл целиком: `_Служебное/сигналы.json` (основной автомат проекта)
    и `_Служебное/<автомат>/сигналы.json` (например, ежемесячная ревизия файлов — `_Служебное/Ревизия/`).
    """
    svc = proj / "_Служебное"
    files = [svc / "сигналы.json"] + (sorted(svc.glob("*/сигналы.json")) if svc.is_dir() else [])
    out = []
    for f in files:
        data = load_json(f)
        for s in data if isinstance(data, list) else []:
            if isinstance(s, dict) and s.get("текст") and s.get("уровень") in ("warn", "crit"):
                out.append({"текст": str(s["текст"]), "уровень": s["уровень"], "дата": s.get("дата")})
    return out


def cells_of(line: str):
    """Ячейки строки markdown-таблицы; `\\|` внутри текста ячейку не режет."""
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def backlog_rows(path: Path):
    rows = []
    if not path.exists():
        return rows
    for line in read(path).splitlines():
        cells = cells_of(line)
        if len(cells) < 4 or not line.strip().startswith("|"):
            continue
        if cells[0] in ("Задача", "") or set(cells[0]) <= set("-: "):
            continue
        rows.append({"t": cells[0], "pr": cells[1] or "P2", "due": cells[2] or None,
                     "moved": cells[3] or None, "note": cells[4] if len(cells) > 4 else "",
                     "debt": cells[5] if len(cells) > 5 else ""})
    return rows


# ── технический долг ───────────────────────────────────────────
DEBT_WEIGHT = {"в": 3, "с": 2, "н": 1}     # цена по последствию: в — числа выпуска, с — ручная работа, н — неудобство


def parse_debt(raw):
    """Пометка «цена · ГГГГ-ММ-ДД · событие» (событие необязательно) → {price, due, event}; пусто или «—» — None;
    иначе ValueError — у вызывающего это ошибка данных «долг», а не тихий пропуск."""
    raw = (raw or "").strip()
    if raw in ("", "—", "-"):
        return None
    parts = [p.strip() for p in raw.split("·")]
    price = parts[0].lower()
    if price not in DEBT_WEIGHT or len(parts) < 2:
        raise ValueError(f"«{raw}» — нужно «в|с|н · ГГГГ-ММ-ДД · событие»")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[1]) or date_or_none(parts[1]) is None:
        raise ValueError(f"«{raw}» — дата не ГГГГ-ММ-ДД")
    return {"price": price, "due": parts[1], "event": " · ".join(parts[2:])}


def debt_state(d, today: dt.date):
    """Просрочен — дата прошла или наступает до конца текущей недели (воскресенье включительно); вес ×2."""
    if d is None:
        return None
    sunday = today + dt.timedelta(days=6 - today.weekday())
    overdue = dt.date.fromisoformat(d["due"]) <= sunday
    return {**d, "overdue": overdue, "weight": DEBT_WEIGHT[d["price"]] * (2 if overdue else 1), "dup": False}


def debt_of(raw, today, errors, p, f, what):
    """Пометка задачи → состояние долга; битая — ошибка данных «долг» и False (вызывающий ставит debt_bad по `is False`)."""
    try:
        return debt_state(parse_debt(raw), today)
    except ValueError as e:
        data_error(errors, "долг", p, f, f"{what[:60]}: {e}")
        return False


def debt_key(p, d):
    """Ключ долга без названия задачи: проект, цена, дата — по нему узнаётся переезд строки бэклога в план."""
    return (p, d["price"], d["due"])


def mark_debt_dups(tasks):
    """Долг, который есть и строкой бэклога, и в шапке плана того же проекта (та же цена и дата), считается один
    раз — по плану: пока план лежит черновиком вне папки проекта, считается строка бэклога.
    Один план гасит одну строку: две строки с той же ценой и датой при одном плане — одна остаётся."""
    in_plans = Counter(debt_key(x["p"], x["debt"]) for x in tasks if x["st"] != "бэклог" and x.get("debt"))
    for x in tasks:
        if x["st"] == "бэклог" and x.get("debt") and in_plans[debt_key(x["p"], x["debt"])] > 0:
            in_plans[debt_key(x["p"], x["debt"])] -= 1
            x["debt"]["dup"] = True


def debt_summary(tasks):
    """Счёт долга: число, просроченные, просроченные цены «в», индекс (сумма весов), разбивка по проектам."""
    live = [x for x in tasks if x.get("debt") and not x["debt"]["dup"]]
    by = {}
    for x in live:
        d = x["debt"]
        row = by.setdefault(x["p"], {"p": x["p"], "count": 0, "overdue": 0, "index": 0})
        row["count"] += 1
        row["overdue"] += d["overdue"]
        row["index"] += d["weight"]
    return {"count": len(live), "overdue": sum(x["debt"]["overdue"] for x in live),
            "overdue_high": sum(x["debt"]["overdue"] and x["debt"]["price"] == "в" for x in live),
            "index": sum(x["debt"]["weight"] for x in live),
            "projects": sorted(by.values(), key=lambda row: (-row["index"], row["p"])),
            "items": [{"p": x["p"], "t": x["t"], "st": x["st"], **x["debt"]} for x in live]}


def read_commands(f: Path, p, errors):
    """Команды из json-списка {id, название, запрос, подтвердить?, подсказка?}; без id или запроса — ошибка данных."""
    if not f.exists():
        return []
    raw = load_json(f)
    if not isinstance(raw, list):
        data_error(errors, "команда", p, f, f"{f.name}: не JSON-список")
        return []
    out = []
    for c in raw:
        if not (isinstance(c, dict) and c.get("id") and c.get("запрос")):
            name = c.get("название", "?") if isinstance(c, dict) else c
            data_error(errors, "команда", p, f, f"{f.name}: нет id или запроса — {name}")
            continue
        x = {"id": str(c["id"]), "title": str(c.get("название") or c["id"]), "prompt": str(c["запрос"])}
        if c.get("подтвердить"):
            x["confirm"] = True
        if c.get("подсказка"):
            x["hint"] = str(c["подсказка"])
        out.append(x)
    return out


# ── git, сессии, демо ──────────────────────────────────────────────────────────────────────────────────────────
def real_git(proj: Path, *args):
    """Вывод git в папке проекта; None — у проекта нет git или git не ответил. Пустой вывод — "".
    Без необязательных замков: сборка идёт по таймеру, и `git status` не должен мешать чужому коммиту."""
    if not (proj / ".git").exists():
        return None
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", str(proj), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def demo_git(demo: dict):
    """git для демо из _активность.json: коммиты по дням («коммиты»), «незакоммичено», даты движения планов
    («изменён»), начало ожидания планов («ждёт_с») и коммиты с меткой плана («коммиты_планов»: [[ISO-время, тема]])."""
    def git(proj: Path, *args):
        name = proj.name
        commits = demo.get("коммиты", {}).get(name, {})
        rel = (name + "/" + args[-1]).replace("\\", "/") if len(args) >= 2 and args[-2] == "--" else None
        if args[:1] == ("status",):
            return "\n".join(["?? файл"] * demo.get("незакоммичено", {}).get(name, 0)) if commits else None
        if not commits and args[:1] == ("log",):
            return None
        if args[:2] == ("log", "-1") and rel:
            # план без даты в демо — «сегодня» демо, а не дата клонирования репозитория
            day = demo.get("изменён", {}).get(rel) or demo.get("сегодня")
            return f"{day}\tdemo" if "%H" in args[2] else day
        if args[:2] == ("log", "-p") and rel:
            day = demo.get("ждёт_с", {}).get(rel)
            return f"{WAIT_MARK}{day}\n@@ -4,0 +4 @@\n+ждёт: да" if day else ""
        if args[:2] == ("log", "-1"):
            return max(commits)
        if args[:1] == ("log",) and args[-1].endswith("%s"):
            return "\n".join(f"{t}\t{s}" for t, s in demo.get("коммиты_планов", {}).get(name, []))
        if args[:1] == ("log",):
            return "\n".join(d for d, n in sorted(commits.items()) for _ in range(n))
        return None
    return git


def claude_folder(path: Path) -> str:
    """Имя папки сессий Claude Code для пути: каждый символ, кроме латиницы и цифр, — «-»."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def claude_projects_dir():
    """Папка сессий Claude Code: $CLAUDE_CONFIG_DIR/projects или ~/.claude/projects."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def session_cwd(f: Path):
    """Рабочая папка сессии — поле cwd в первых записях её .jsonl; не нашлась — None."""
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for _, line in zip(range(50), fh):
                m = re.search(r'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"', line)
                if m:
                    return Path(json.loads(f'"{m.group(1)}"'))
    except OSError:
        pass
    return None


def sessions_by_day(root: Path, claude_projects: Path):
    """Сессии Claude Code по (проект, дата): файл *.jsonl в <папка сессий>/<путь>, дата — последняя запись.
    Проект — по полю cwd сессии: имя папки сессий ненадёжно (кириллица в нём становится «-», имена совпадают).
    Сессии в подпапках проекта считаются за проект."""
    c = Counter()
    if not claude_projects.is_dir() or not root.is_dir():
        return c
    base = str(root.resolve()).casefold()
    prefix = claude_folder(root.resolve()).casefold()
    for d in claude_projects.iterdir():
        if not d.is_dir() or not d.name.casefold().startswith(prefix):
            continue
        for f in d.glob("*.jsonl"):
            cwd = session_cwd(f)
            if not cwd or not str(cwd).casefold().startswith(base):
                continue
            parts = Path(str(cwd)[len(base):].lstrip("\\/")).parts
            if parts and (root / parts[0]).is_dir():
                c[(parts[0], dt.date.fromtimestamp(f.stat().st_mtime).isoformat())] += 1
    return c


def activity(proj: Path, days, git, sess):
    log = git(proj, "log", "--since=" + days[0].isoformat() + "T00:00", "--format=%cs")
    cc = Counter(log.split()) if log else Counter()
    return {"commits": [cc.get(d.isoformat(), 0) for d in days],
            "sessions": [sess.get((proj.name, d.isoformat()), 0) for d in days]}


def active(P):
    return sum(P["activity"]["commits"]) + sum(P["activity"]["sessions"]) > 0


# ── планы и задачи ─────────────────────────────────────────────────────────────────────────────────────────────
def steps_info(text: str):
    """[отмечено, всего] шагов и текст ближайшего неотмеченного шага, если это СТОП."""
    lines = re.findall(r"(?m)^\s*-\s\[( |x|X)\]\s*(.*)$", прогноз.section(text))
    stop = None
    for b, t in lines:
        if b == " ":
            if "СТОП" in t:
                stop = re.split(r"\s+—\s+|\.\s", re.sub(r"\*\*", "", t).strip())[0][:120]
            break
    return [sum(1 for b, _ in lines if b != " "), len(lines)], stop


def verified_mark(text):
    """Фаза «закрытие»: в «Отклонениях» есть запись прогона — строка «- <дата>, /verify …» (или /cycle:verify);
    упоминание /verify внутри другой записи («ревью перенесено в /cycle:verify») не считается."""
    dev = re.search(r"(?ms)^##\s+Отклонения\s*$(.*?)(?=^##\s|\Z)", text)
    return bool(dev and re.search(r"(?m)^\s*-\s*\**\s*\d{4}-\d{2}-\d{2}[,:]?\s*`?/(cycle:)?verify\b", dev.group(1)))


def check_due(due, p, f: Path, what, errors, plan=False):
    """Срок датой или None. Пусто — нет срока; «—» — тоже нет срока, у плана с пометкой в ошибках данных;
    иное — ошибка данных «срок»."""
    due = (due or "").strip()
    if not due:
        return None
    if due in ("—", "-"):
        if plan:
            data_error(errors, "срок", p, f, f"«{due}» — {what}")
        return None
    if date_or_none(due) is None:
        data_error(errors, "срок", p, f, f"«{due}» — {what}")
        return None
    return due[:10]


def read_plan(proj: Path, f: Path, git, errors, wait_cache=None):
    """Открытый план задачей; без шапки и с неизвестным статусом — в ошибки данных."""
    text = read(f)
    fm = front_matter(text)
    st = fm.get("статус", "")
    if not fm:
        data_error(errors, "без шапки", proj.name, f, f.name)
        return None
    if st == "закрыт":
        return None
    if st not in OPEN_STATUSES:
        data_error(errors, "неизвестный статус", proj.name, f, f"«{st}» — {f.name}")
        return None
    title = re.search(r"(?m)^#\s+(.+)$", text)
    last = (git(proj, "log", "-1", "--format=%cs%x09%H", "--", f.relative_to(proj).as_posix()) or "").split("\t")
    moved = last[0] or dt.date.fromtimestamp(f.stat().st_mtime).isoformat()
    head = last[1] if len(last) > 1 else ""      # последний коммит файла — в ключ кэша даты ожидания
    step, stop = steps_info(text)
    x = {"id": f"{proj.name}/{f.stem}", "p": proj.name, "t": title.group(1).strip() if title else f.stem,
         "st": st, "pr": fm.get("приоритет") or "P2", "due": check_due(fm.get("срок"), proj.name, f, f.name, errors, plan=True),
         "moved": moved, "step": step, "stop": stop,
         "ready": step[1] > 0 and step[0] == step[1] and st != "отложен",
         "wait": wait_text(fm.get("ждёт")), "file": str(f), "verified": verified_mark(text),
         "debt_raw": fm.get("долг", ""), "outside": fm.get("наружу", "").startswith("да"), "plan_steps": прогноз.steps(text)}
    x["wait_since"] = wait_since(proj, f, text, git, {} if wait_cache is None else wait_cache, head) if x["wait"] else None
    for s in x["plan_steps"]:
        if s["bad"]:
            data_error(errors, "оценка", proj.name, f, f"{s['key']}: у открытого шага «⏱ ~N мин», у отмеченного «⏱ N мин» — {f.name}")
    x["next"] = plan_next(x)
    return x


ADMIT_RE = re.compile(r"допуск к выдаче")
NO_WAIT = {"", "—", "-"}      # «ждёт: —» в настоящих планах — «ничего не ждёт»


def wait_text(v):
    """Текст поля `ждёт:`; пустое и прочерк — None."""
    v = (v or "").strip()
    return None if v in NO_WAIT else v


WAIT_LINE_RE = re.compile(r"(?m)^ждёт:[ 	]*(.*)$")


WAIT_CACHE_VER = "2"        # меняется вместе с логикой wait_start: старые записи кэша не подходят


def wait_since(proj: Path, f: Path, text: str, git, cache: dict, head: str = ""):
    """С какой даты план ждёт без перерыва: коммит, с которого
    `ждёт:` непусто подряд, — переформулировка вопроса не сбрасывает, очистка сбрасывает. Один `git log -p` по файлу,
    коммиты от новых к старым. Кэш — по пути, хешу текста, последнему коммиту файла и версии логики: история меняется и без
    смены текста (коммит, очистка и возврат). Нет строки или истории — None, возраст тогда по moved; сбой git не кэшируется."""
    m = WAIT_LINE_RE.search(text)
    if not m or wait_text(m.group(1).strip()) is None:
        return None
    h = hashlib.sha1(f"{WAIT_CACHE_VER}|{head}|{text}".encode("utf-8")).hexdigest()
    hit = cache.get(str(f))
    if hit and hit.get("h") == h:
        return hit.get("d")
    try:
        rel = f.relative_to(proj).as_posix()
    except ValueError:
        rel = str(f)
    out = git(proj, "log", "-p", "-U0", "--format=" + WAIT_MARK + "%cs", "--", rel)
    d = wait_start(out or "")
    if out is not None:                      # None — git не ответил: в следующий раз спросить снова
        cache[str(f)] = {"h": h, "d": d}
    return d


WAIT_MARK = chr(1) + "COMMIT "       # начало коммита в выводе git log -p; не пробельный: real_git обрезает пробелы, chr(30) тоже


HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
HEAD_LINES = 30             # шапка плана — в первых строках файла; `ждёт:` ниже — текст тела (пример, цитата), не поле


def wait_start(log: str):
    """Дата начала непрерывного ожидания по выводу `git log -p -U0 --format=<WAIT_MARK>%cs`: идём от новых коммитов
    к старым, пока строка `ждёт:` до коммита была непустой; коммит, где она стала непустой, — начало. Строки берутся
    только из шапки (номер строки по заголовку куска диффа не больше HEAD_LINES)."""
    start = None
    for chunk in log.split(WAIT_MARK)[1:]:
        day, _, diff = chunk.partition(chr(10))
        plus = minus = None
        old = new = HEAD_LINES + 1
        for line in diff.splitlines():
            m = HUNK_RE.match(line)
            if m:
                old, new = int(m.group(1)), int(m.group(2))
                continue
            if line.startswith("-") and not line.startswith("---"):
                if line.startswith("-ждёт:") and minus is None and old <= HEAD_LINES:
                    minus = line[len("-ждёт:"):].strip()
                old += 1
            elif line.startswith("+") and not line.startswith("+++"):
                if line.startswith("+ждёт:") and plus is None and new <= HEAD_LINES:
                    plus = line[len("+ждёт:"):].strip()
                new += 1
        if plus is None and minus is None:
            continue
        if plus is None or wait_text(plus) is None:      # здесь `ждёт:` убрали или очистили — ожидание началось позже
            break
        start = day.strip() if date_or_none(day.strip()) else start
        if minus is None or wait_text(minus) is None:    # до коммита строки не было или она была пустой — начало
            break
    return start


def wait_cache_file(state):
    """Файл кэша дат ожидания в папке состояния монитора; без папки — кэш только на одну сборку."""
    return Path(state) / "ждёт-с.json" if state else None


def load_wait_cache(state):
    f = wait_cache_file(state)
    try:
        data = json.loads(read(f)) if f and f.exists() else {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_wait_cache(state, cache):
    f = wait_cache_file(state)
    if not f:
        return None
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(f, json.dumps(cache, ensure_ascii=False))
    except OSError:
        pass
    return f


def waits(x):
    """План ждёт пользователя: «ждёт вас» или «в работе» с непустым `ждёт:`. Причина, действие и счётчик «ждёт» —
    по этому признаку; полоса фаз и «Сейчас» — по статусу (lead_kind)."""
    return x["st"] == "ждёт вас" or (x["st"] == "в работе" and bool(x.get("wait")))


def plan_next(x):
    """Что дальше с планом: admit — ждёт допуска к выдаче, даже с
    неотмеченным шагом «СТОП: допуск»; wait — ждёт названного действия, даже если все шаги отмечены; close — шаги
    отмечены и verify прошёл; verify — шаги отмечены; None — исполнение, план, черновик. Рендерер и вкладка VS Code
    берут это поле, а не выводят состояние сами."""
    if waits(x) and x.get("wait"):
        return "admit" if ADMIT_RE.search(x["wait"]) else "wait"
    if x.get("ready"):
        return "close" if x.get("verified") else "verify"
    return None


def backlog_tasks(name, bl: Path, errors):
    out = []
    for i, r in enumerate(backlog_rows(bl)):
        out.append({"id": f"{name}/бэклог/{i}", "p": name, "t": r["t"], "st": "бэклог", "pr": r["pr"],
                    "due": check_due(r["due"], name, bl, r["t"][:60], errors), "moved": r["moved"],
                    "step": None, "stop": None, "ready": False, "wait": None, "file": str(bl), "note": r["note"],
                    "next": None, "debt_raw": r["debt"]})
    return out


def task_reasons(x, today, th):
    """Причины внимания задачи; заодно age (дней без движения) и limit (порог статуса)."""
    r = []
    due, moved = date_or_none(x.get("due")), date_or_none(x.get("moved"))
    age = (today - moved).days if moved else None
    if x["st"] == "бэклог":
        lim = th["бэклог_P3_дней"] if x["pr"] == "P3" else th["бэклог_P1_P2_дней"]
    else:
        lim = {"в работе": th["в_работе_дней"], "ждёт вас": th["ждёт_вас_дней"],
               "утверждён": th["утверждён_не_начат_дней"]}.get(x["st"])
    x["age"], x["limit"] = age, lim
    since = date_or_none(x.get("wait_since"))
    x["wait_age"] = ((today - since).days if since else age) if waits(x) else None
    marks = sorted(th["ждёт_пометки_дней"], reverse=True)
    x["wait_mark"] = next((f">{m}" for m in marks if x["wait_age"] is not None and x["wait_age"] > m), None)
    if due:
        left = (due - today).days
        if left < 0:
            r.append({"kind": "crit", "text": f"просрочено на {-left} дн."})
        elif left <= th["срок_скоро_дней"]:
            r.append({"kind": "warn", "text": "срок сегодня" if left == 0 else f"срок через {left} дн."})
    d = x.get("debt")
    if d and d["overdue"] and d["price"] == "в" and not d["dup"]:
        r.append({"kind": "crit", "text": "долг в просрочен" + (f" · {d['event']}" if d["event"] else f" · {d['due']}")})
    if x.get("next") == "verify":
        r.append({"kind": "ready", "text": "шаги выполнены — /cycle:verify"})
    elif x.get("next") == "close":
        r.append({"kind": "ready", "text": "проверено — /cycle:close-task"})
    elif waits(x):
        r.append({"kind": "wait", "text": f"ждёт вас {x['wait_age']} дн." + (f": {x['wait']}" if x.get("wait") else "")})
    elif x["st"] == "черновик":
        r.append({"kind": "wait", "text": "черновик: утвердить план"})
    elif lim is not None and age is not None and age > lim:
        if x["st"] == "бэклог":
            r.append({"kind": "stale", "text": f"в бэклоге {age} дн." + (" — удалить?" if x["pr"] == "P3" else "")})
        elif x["st"] == "утверждён":
            r.append({"kind": "stale", "text": f"утверждён, не начат {age} дн."})
        else:
            r.append({"kind": "stale", "text": f"без движения {age} дн. (порог {lim})"})
    return r


def has(x, kind):
    return any(r["kind"] == kind for r in x["reasons"])


# ── «Нужно вам»: действие пользователя, его цена в минутах и что оно разблокирует ──
# Тип действия — по словам в тексте `ждёт:`; побеждает первое совпадение, поэтому порядок значим: редкие дорогие
# действия (регистрация) раньше частых дешёвых («ок»). shortcut: эвристика по словам, предел — тест
# test_тип_действия_по_словам; точнее не будет, пока у СТОПов нет поля с типом действия.
ACTION_TYPES = (
    ("регистрация", r"регистрац|\bключ|парол|бакет|логин|oauth"),
    ("открыть программу", r"открыть|open|desktop|запуст|обновить модель|pbip"),
    ("отправить", r"письм|отправ|запрос|push|разослать|написать"),
    ("чтение", r"прочит|посмотр|показ|страниц|провер|свер|взглян|отчёт|замер|чтение"),
    ("ок", r"^ок\b|«ок»|утверд|подтверд|согласовано|закрыть"),
)
WAITS_FOR_DATE_RE = re.compile(r"~?\b\d{1,2}\.\d{2}\b")   # «замер A/B ~14.11»: ждёт даты, а не пользователя


def action_type(text: str) -> str:
    low = (text or "").lower()
    for kind, pattern in ACTION_TYPES:
        if re.search(pattern, low):
            return kind
    return "решение"


def task_action(x, th):
    """Поля action, atype, minutes, unblock, score у задач четырёх источников решения 27: готовый план,
    черновик, «ждёт вас», строка бэклога P1 с истёкшим сроком; у остальных — None (в «Нужно вам» они остаются
    по старым причинам, но без действия и в конце списка). Разблокирует (в шагах): черновик и «ждёт вас» —
    оставшиеся шаги; готовый план и строка бэклога — 1 (само закрытие или решение)."""
    x["action"] = x["atype"] = x["minutes"] = x["unblock"] = x["score"] = None
    if x.get("next") == "verify":
        action, kind = "запустить /cycle:verify", "ок"
    elif x.get("next") == "close":
        action, kind = "закрыть: /cycle:close-task", "ок"
    elif x["st"] == "черновик":
        action, kind = "утвердить план", "решение"
    elif waits(x):
        wait = x.get("wait") or ""
        if WAITS_FOR_DATE_RE.search(wait) and re.search(r"замер|после", wait.lower()):
            return
        action = wait or (f"решение: {x['stop']}" if x.get("stop") else "решение по СТОП")
        kind = action_type(action)
    elif x["st"] == "бэклог" and x["pr"] == "P1" and has(x, "crit"):
        action, kind = "решить: делать или отложить", "решение"
    else:
        return
    minutes = th["нужно_вам_минуты"][kind]
    step = x.get("step")
    unblock = max(1, step[1] - step[0]) if step and step[1] and not x.get("ready") else 1
    x.update({"action": action, "atype": kind, "minutes": minutes, "unblock": unblock,
              "score": round(unblock / minutes, 2)})


# ── полосы по состоянию и живые сессии ───────────────
# «Ждёт внешнего»: ответ от кого-то, перевыгрузка, дата замера «~14.11» (не «~2.10 ч» и не «~1.5 часа»), имя внешнего участника
# из настроек («внешнее»: основа слова и окончание до трёх букв; сокращение заглавными — целым словом). Дата без «~» — не
# признак: «СТОП 9.6» и «версия 3.10» не даты. Слова вашего действия сильнее словаря: «СТОП 4 — проверка экономистами»
# и «согласовать с юристом» ждут вас. Пометка «внешнее — …» в начале сильнее всего.
EXTERNAL_RE = re.compile(r"\bответ(?:а|ы|ов)?\s+(?:от\b|экономист|заказчик|поставщик)|\bот\s+(?:экономист|заказчик|поставщик)"
                         r"|перевыгрузк|~\s?\d{1,2}\.(?:0[1-9]|1[0-2])\b(?!\s*(?:ч|мин|млн|тыс|руб|₽|%))", re.IGNORECASE)
MINE_RE = re.compile(r"\bСТОП\b|\bок\b|согласов|\bреш(?:ить|ение)|утверд|подтверд", re.IGNORECASE)


def is_external(wait, th):
    """Ждёт не пользователя; допуск к выдаче — всегда решение пользователя."""
    if not wait or ADMIT_RE.search(wait):
        return False
    if re.match(r"внешнее\b", wait, re.IGNORECASE):
        return True
    if MINE_RE.search(wait):
        return False
    def named(w):
        return re.search(rf"\b{re.escape(w)}\b", wait) if w.isupper() else re.search(rf"\b{re.escape(w)}\w{{0,3}}\b", wait, re.IGNORECASE)
    return bool(EXTERNAL_RE.search(wait) or any(named(w) for w in th.get("внешнее") or []))


def live_sessions(root: Path, th, now, known, ready=None, logs=None, scope=None):
    """Сессии, в которых сейчас идёт ответ: файл-отметка `старт-<сессия>.txt` в папке настройки «живые.старты» моложе
    порога «живые.часов» (первая строка — ISO-время начала ответа, вторая — рабочая папка; пишет хук на начале ответа,
    удаляет хук Stop). Время журнала не смотрим: долгая команда его не меняет. План — из журнала самой сессии (logs).
    Без настройки отметок — только сессии, которые ждут фоновую задачу (bg_sessions)."""
    cfg = th.get("живые") or {}
    starts = Path(os.path.expanduser(cfg["старты"])) if cfg.get("старты") else None
    if starts and not starts.is_absolute():
        starts = root / starts              # относительный путь — от папки проектов (так задаёт демо)
    logs = Path(logs) if logs else None
    out = []
    for f in sorted(starts.glob("старт-*.txt")) if starts and starts.exists() else []:
        sid = f.stem[len("старт-"):]
        try:
            lines = read(f).splitlines()
            since = dt.datetime.fromisoformat(lines[0].strip())
        except (OSError, ValueError, IndexError):
            continue                        # хук пишет файл прямо сейчас или он битый
        if not dt.timedelta(0) <= now - since <= dt.timedelta(hours=cfg.get("часов", 2)):
            continue
        log = next(iter(logs.glob(f"*/{sid}.jsonl")), None) if logs and logs.exists() else None
        try:
            rec = сессии_планов.scan(log, root) if log else None
        except OSError:
            rec = None
        plan = сессии_планов.current_plan(rec, known) if rec else None
        cwd = (lines[1].strip() if len(lines) > 1 else "") or (rec or {}).get("cwd") or ""
        try:
            p = Path(cwd).resolve().relative_to(root.resolve()).parts[0] if cwd else None
        except (ValueError, IndexError):
            p = None
        if plan or p:
            # идущий шаг: активное время по журналу и то, что идёт после последней записи (долгая команда журнал не пишет)
            end = сессии_планов.moment(rec["end"]).astimezone().replace(tzinfo=None) if rec and rec["end"] else since
            step = (rec["step_minutes"] if rec else 0) + max(0.0, (now - max(end, since)).total_seconds() / 60)
            out.append({"sid": sid, "p": plan.split("/")[0] if plan else p, "plan": plan, "sure": bool(plan),
                        "since": since.strftime("%Y-%m-%d %H:%M"), "step_minutes": round(step),
                        "began": rec["start"] if rec else None})
    return out + (bg_sessions(root, th, now, known, logs, {s["sid"]: s["plan"] for s in out}, ready or {}, scope) if logs else [])


def bg_over(x):
    """Фон идущего шага дольше всех своих прогонов."""
    return bool(((x.get("bg") or {}).get("est") or {}).get("over"))


def dur_text(minutes):
    """«3 ч 30 мин», «45 мин»."""
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} ч {m} мин" if h and m else f"{h} ч" if h else f"{m} мин"


def bg_by_plan(fresh, current, named, ready, answering):
    """[(план, его фоновые задачи)] одной сессии: задача — плану,
    названному в её команде; остальные — плану сессии. План сессии, у которого своих задач нет, ждёт чужие: шаги открыты —
    показывает их, все отмечены — стоит в очереди сессии (mark_queued). answering — сессия сейчас отвечает: её план уже «идёт»,
    чужие задачи ему не нужны, а свои видны, только если он ждёт вас (set_sessions)."""
    groups = {}
    for b, plan in zip(fresh, named):
        groups.setdefault(plan or current, []).append(b)
    if answering:
        if current not in ready:            # план неизвестен или закрыт — строка «идёт» у сессии уже есть
            groups.pop(current, None)
    elif current in ready and current not in groups and not ready[current]:
        groups[current] = fresh
    return list(groups.items())


def bg_sessions(root: Path, th, now, known, logs: Path, answering, ready, scope=None):
    """Сессии, которые ждут фоновую задачу без отчёта: запуск моложе «фон_часов»;
    журнал старше порога такой задачи не содержит. Запись как у живой сессии плюс bg — на каждый план, которому принадлежит
    фон. answering — {сессия, которая сейчас отвечает: её план}; ready — {открытый план: все шаги отмечены}."""
    hours = (th.get("живые") or {}).get("фон_часов")
    if not hours or not logs.exists():
        return []
    edge = time.time() - hours * 3600
    out = []
    for log in сессии_планов.journals(logs, scope):
        try:
            if log.stat().st_mtime < edge:
                continue
            fresh = [b for b in сессии_планов.pending_bg(log) if b["since"]
                     and now - local(b["since"]) <= dt.timedelta(hours=hours)]
            rec = сессии_планов.scan(log, root) if fresh else None
        except OSError:
            continue
        if not fresh:
            continue
        plan = сессии_планов.current_plan(rec, known)
        try:
            p = Path(rec["cwd"]).resolve().relative_to(root.resolve()).parts[0] if rec.get("cwd") else None
        except (ValueError, IndexError):
            p = None
        named = [сессии_планов.named_plan(b["plans"], known, rec["cwds"], ready) for b in fresh]
        session_plan = answering.get(log.stem, plan)
        for plan, tasks in bg_by_plan(fresh, session_plan, named, ready, log.stem in answering):
            if not (plan or p):
                continue
            first, since = tasks[0], local(tasks[0]["since"])      # подпись и время — одной задачи, самой ранней
            # активное время сессии — время шага её плана; у плана, названного в задаче, шаг идёт с её запуска
            minutes = rec["step_minutes"] if plan == session_plan else max(0.0, (now - since).total_seconds() / 60)
            out.append({"sid": log.stem, "p": plan.split("/")[0] if plan else p, "plan": plan, "sure": bool(plan),
                        "since": since.strftime("%Y-%m-%d %H:%M"), "step_minutes": round(minutes), "began": rec["start"],
                        "bg": {"desc": (first["desc"] or first.get("script") or first["kind"])
                               + (f" и ещё {len(tasks) - 1}" if len(tasks) > 1 else ""),
                               "kind": first["kind"], "n": len(tasks), "since": since.strftime("%Y-%m-%d %H:%M"),
                               "script": first.get("script"), "args": first.get("args", "")}})
    return out


def mark_queued(tasks, live, now, hours):
    """queued — подпись плана в очереди живой сессии: шаги
    отмечены, вас не ждёт, последней над ним работала сессия, которая сейчас отвечает или ждёт фон, не раньше «фон_часов»
    назад. Проверку и закрытие она запустит сама."""
    busy = {}
    for s in live:
        if s["plan"]:
            busy.setdefault(s["sid"], []).append(сессии_планов.slug(s["plan"].split("/", 1)[1]))
    live_ids = {s["sid"] for s in live}
    for x in tasks:
        x["queued"] = None
        if not hours or x["live"] or waits(x) or x.get("next") not in ("verify", "close") or not x.get("sessions"):
            continue
        last = max(x["sessions"], key=lambda s: сессии_планов.moment(s["at"]))
        if last["sid"] in live_ids and now - local(last["at"]) <= dt.timedelta(hours=hours):
            names = list(dict.fromkeys(busy.get(last["sid"], [])))
            x["queued"] = "в очереди сессии" + (f", сейчас: {', '.join(names)}" if names else "")


def local(ts):
    """Метка журнала (UTC) — местное время без пояса, как now сборки."""
    return сессии_планов.moment(ts).astimezone().replace(tzinfo=None)


def index_file(state):
    """Файл указателя «сессия → планы» в папке состояния монитора, с версией разбора в имени; без папки — указатель
    только на одну сборку (журналы читаются каждый раз)."""
    return сессии_планов.versioned(Path(state) / "сессии-планов.json") if state else None


def plan_sessions(root: Path, logs, state, known, scope=None):
    """({план: [сессия]}, закрытые СТОПы [(минуты вашей работы, вид действия)], завершённые фоновые команды
    [{script, args, minutes}], записи сессий) по журналам logs; нет журналов — пусто."""
    if not logs:
        return {}, [], [], {}
    records = сессии_планов.index(Path(logs), index_file(state), root, scope=scope)
    stops = [(m, action_type(text)) for rec in records.values() for m, text in rec["stops"]]
    runs = [r for rec in records.values() for r in rec.get("bg_runs") or []]
    return сессии_планов.by_plan(records, known), stops, runs, records    # records — и для панели «Сессии»


BG_MIN_RUNS = 3         # прогонов скрипта меньше — срок фона по истории шагов


def bg_estimate(bg, runs, now):
    """Срок фоновой команды по её прошлым прогонам: с тем же набором аргументов, их
    меньше трёх — все прогоны скрипта, и тех меньше — None (срок по истории шагов). Остаток — по прогонам длиннее уже
    прошедшего; таких нет — over: фон идёт дольше всех прогонов."""
    if not bg.get("script"):
        return None
    mine = [r["minutes"] for r in runs if r["script"] == bg["script"]]
    same = [r["minutes"] for r in runs if r["script"] == bg["script"] and r["args"] == bg.get("args", "")]
    v = same if len(same) >= BG_MIN_RUNS else mine
    if len(v) < BG_MIN_RUNS:
        return None
    elapsed = max(0.0, (now - dt.datetime.fromisoformat(bg["since"])).total_seconds() / 60)
    longer = [m - elapsed for m in v if m > elapsed]
    est = {"n": len(v), "basis": f"по {len(v)} {plural(len(v), 'прогону', 'прогонам', 'прогонам')} {bg['script']}"
           + ("" if v is same else " (любые аргументы)"), "elapsed": round(elapsed), "max": round(max(v)), "over": not longer}
    if longer:
        est["p50"], est["p85"] = (round(x, 1) for x in прогноз.spread(longer))
    return est


# Номера шагов из темы «<слаг>: шаг N — …»: 3, 6а, 9.6, «1–2», «3, 5 и 10»; «добавлены шаги 9–11» — не сделанные шаги
STEP_SUBJECT_RE = re.compile(r"^\s*шаг\w*\s+((?:\d+(?:\.\d+)?[а-я]?(?:\s*[–-]\s*\d+)?(?:\s*,\s*|\s+и\s+)?)+)")
COMMITS_DAYS = 180          # окно коммитов для «что сделано» у сессий; график берёт из него последние 30 дней


def subject_steps(rest):
    m = STEP_SUBJECT_RE.match(rest)
    out = []
    for a, letter, b in re.findall(r"(\d+(?:\.\d+)?)([а-я]?)(?:\s*[–-]\s*(\d+))?", m.group(1) if m else ""):
        out += [str(n) for n in range(int(a), int(b) + 1)] if b and "." not in a and int(a) < int(b) < int(a) + 50 else [a + letter]
    return out


def plan_commits(proj: Path, git, today: dt.date):
    """[(время, слаги, тема)] — коммиты проекта с меткой «<слаг>: …» или «<слаг>, <слаг>: …»."""
    since = (today - dt.timedelta(days=COMMITS_DAYS)).isoformat()
    log = git(proj, "log", "--since=" + since + "T00:00", "--format=%cI%x09%s") or ""
    out = []
    for line in log.splitlines():
        t, _, subject = line.partition("\t")
        head, sep, rest = subject.partition(":")
        if sep:
            out.append((dt.datetime.fromisoformat(t), {w.strip() for w in head.split(",")}, rest))
    return out


def own_commits(slug, commits, slugs):
    """Коммиты плана: метка — его слаг или сокращение слага, которое подходит единственному плану проекта."""
    def mine(word):
        return word == slug or (word not in slugs and len(word) >= 5 and [s for s in slugs if s.startswith(word)] == [slug])
    return [(t, rest) for t, words, rest in commits if any(mine(w) for w in words)]


def set_sessions(x, rows, mine, days, live, now):
    """Сессии плана, «↗» (последняя сессия выполнения, нет её — последняя), активность по дням и последняя
    активность active: идёт сейчас, иначе последняя сессия по плану или коммит с его меткой, нет их — коммит файла плана.
    shortcut: коммит достаётся каждой сессии плана, в чьё время он попал, — две сессии одного плана сразу редки."""
    live_ids = {s["sid"] for s in live}
    x["sessions"] = []
    for s in rows:
        start, end = сессии_планов.moment(s["start"]), сессии_планов.moment(s["end"])
        done = {n for t, rest in mine if start <= t <= end for n in subject_steps(rest)}
        x["sessions"].append({**s, "steps": sorted(done, key=lambda n: (float(re.match(r"\d+(?:\.\d+)?", n).group()), n)), "live": s["sid"] in live_ids})
    x["session"] = next((s["sid"] for s in rows if s["role"] == "выполнение"), rows[0]["sid"] if rows else None)
    x["live_sid"] = next((s["sid"] for s in live if s["plan"] == x["id"]), None)
    x["bg"] = next((s["bg"] for s in live if s["plan"] == x["id"] and s.get("bg")), None) \
        if waits(x) or not any(s["plan"] == x["id"] and not s.get("bg") for s in live) else None      # отвечает — «идёт», не фон
    commits_by_day = Counter(t.astimezone().date() for t, _ in mine)
    sessions_by_date = Counter(d for s in rows for d in s["days"])
    x["activity"] = {"commits": [commits_by_day.get(d, 0) for d in days],
                     "sessions": [sessions_by_date.get(d.isoformat(), 0) for d in days]}
    touched = [сессии_планов.moment(s["at"]) for s in rows] + [t for t, _ in mine]
    x["active"] = moment_text(now) if x["live"] else moment_text(max(touched).astimezone()) if touched else x.get("moved")


def busy_elsewhere(s, rows):
    """У плана своя сессия, которая работала уже после начала сессии s: s — чужая сессия той же папки
    (например, разовая правка в папке проекта, пока сессия плана ждёт «продолжай»).
    Сессия, начатая после конца прежней сессии плана, — продолжение, догадка остаётся."""
    began = сессии_планов.moment(s["began"]) if s.get("began") else None
    return bool(began) and any(r["sid"] != s["sid"] and r.get("end") and сессии_планов.moment(r["end"]) >= began for r in rows)


def match_live(live, tasks, by_plan=None):
    """План живой сессии: названный ею самой; иначе единственный «в работе» без `ждёт:` в проекте — «вероятно»,
    если у плана нет своей сессии, работавшей уже после начала этой (busy_elsewhere); неоднозначно — без плана.
    Проставляет задачам live: «уверенно» | «вероятно» | None."""
    by_id = {x["id"]: x for x in tasks if x["st"] != "бэклог"}
    by_plan = by_plan or {}
    for x in tasks:
        x["live"] = None
    for s in live:
        if s["plan"] not in by_id:          # закрытый план или сессия без плана
            mine = [x for x in by_id.values() if x["p"] == s["p"] and x["st"] == "в работе" and not waits(x)
                    and not x.get("ready") and not busy_elsewhere(s, by_plan.get(x["id"], []))]
            s["plan"], s["sure"] = (mine[0]["id"], False) if len(mine) == 1 and not s["sure"] else (None, False)
        if s["plan"]:
            x = by_id[s["plan"]]
            x["live"] = "уверенно" if s["sure"] or x["live"] == "уверенно" else "вероятно"


def set_lane(x, th):
    """Полоса, её причина и группа внутри «Нужно вам»: check — проверить или допустить, decide — решить, start — запустить,
    backlog — просроченный бэклог и долг. «Скоро понадобитесь» отделяет от «работает» прогноз."""
    nxt, wait = x.get("next"), x.get("wait")
    if x["st"] == "бэклог":
        lane, group = ("now", "backlog") if has(x, "crit") else (None, None)
    elif x["st"] in ("черновик", "отложен"):
        lane, group = "parked", None
    elif nxt == "admit":
        lane, group = "now", "check"
    elif waits(x):
        lane, group = ("external", None) if is_external(wait, th) else ("now", "decide")
    elif x["live"] or x.get("queued"):
        lane, group = "running", None
    else:
        lane, group = "now", "check" if nxt in ("verify", "close") else "start"
    x["lane"], x["lane_group"] = lane, group
    bg = x.get("bg")
    run_why = (("⚠ фон дольше обычного — проверьте, не завис ли: " if bg_over(x) else "фон: ") + f"{bg['desc']}, с {bg['since'][11:16]}") \
        if bg else x.get("queued") or "идёт сессия"
    x["lane_why"] = {"external": wait, "running": run_why, "parked": "отложен" if x["st"] == "отложен" else "черновик — утвердить план"}.get(
        lane, "запустить — «продолжай»" if group == "start" else x.get("action") or wait or None) if lane else None


# ── прогноз плана и очередь ваших действий ─────────────────────
def my_item(key, name, th, stops, deps=(), quick=False, asked=False):
    """Ваше действие: на СТОПе — время по истории СТОПов, у запуска проверки и закрытия — минуты вида из порогов.
    asked — названо в `ждёт:`."""
    kind = "ок" if quick else action_type(name)
    minutes = th["нужно_вам_минуты"][kind]
    p50, p85, n = (float(minutes), float(minutes), 0) if quick else прогноз.my_minutes(stops, kind, minutes)
    return {**прогноз.item(key, name, "me", p50, p85, deps), "n": n, "asked": asked}


def asked_now(x, todo):
    """({ключ СТОПа: имя действия}, ключ шага, который держит решение вне СТОПов) — чего план ждёт от вас сейчас.
    СТОП — по номеру в `ждёт:`, без номера или с неизвестным номером — ближайший открытый; не назван ни СТОП, ни шаг —
    открытый СТОП, если план стоит на нём."""
    wait = x.get("wait") or ""
    keys, open_stops = [s["key"] for s in todo], [s["key"] for s in todo if s["stop"]]
    found = прогноз.refs(wait, [], set(keys))
    named = [k for k in found if k in open_stops]
    if not named and open_stops and ("СТОП" in wait or not wait or x.get("next") == "admit" or not found and todo[0]["stop"]):
        named = open_stops[:1]
    if named:
        title = {s["key"]: s["title"] for s in todo}
        return {k: title[k] if len(named) > 1 or not wait else wait for k in named}, None
    return {}, (found or keys or [None])[0]


def open_steps(x):
    """Неотмеченные шаги плана; шаг с открытыми вложенными — не работа сам по себе: его заменяют вложенные."""
    todo = [s for s in x["plan_steps"] if not s["done"]]
    inner = {}
    for s in todo:
        inner.setdefault(s["parent"], []).append(s["key"])
    return [{**s, "deps": [k for d in s["deps"] for k in inner.get(d, [d])]} for s in todo if s["key"] not in inner]


def chain(x, th, hist, stops, elapsed, bg_est=None):
    """Что осталось по плану: {items — звенья прогноз.item, why — почему прогноза нет, basis — наименьшее число наблюдений
    у шагов, step — идущий шаг живой сессии {key, elapsed, p50, over}}. bg_est — срок фоновой команды идущего шага
    по её прогонам (bg_estimate): он заменяет историю шагов; over — фон дольше всех прогонов, дальше время неизвестно."""
    items, todo = [], open_steps(x)
    out = {"items": items, "why": None, "basis": None, "step": None}

    def admit():
        names = [i["name"] for i in items if i["kind"] == "me"] + [s["title"] for s in todo if s["stop"]]
        if x["outside"] and items and not any("допуск" in n.lower() for n in names):
            items.append(my_item("допуск", "допуск к выдаче", th, stops, [i["key"] for i in items]))
        return out

    if x.get("next") in ("verify", "close"):
        if x["live"] or x.get("queued"):
            out["why"] = x.get("queued") or "мало данных: идёт проверка"
            items.append({**прогноз.item("проверка", "проверка", "ag", None, None), "n": 0})
        else:
            items.append(my_item("вы", x["action"], th, stops, quick=True, asked=True))
        return admit() if x["next"] == "verify" else out
    if not x["plan_steps"]:
        out["why"] = "мало данных: в плане нет шагов с галочками"
        items.append({**прогноз.item("план", "работа по плану", "ag", None, None), "n": 0})
    asked, held = asked_now(x, todo) if waits(x) else ({}, None)
    if waits(x) and not asked:                  # решение, которого в шагах нет
        for i in items:
            i["deps"] = ["вы"]
        items.append(my_item("вы", x.get("wait") or x["action"] or "решение", th, stops, asked=True))
    left = {s["key"] for s in todo}
    for s in todo:
        deps = [] if s["key"] in asked else s["deps"] + (["вы"] if s["key"] == held else [])
        if s["stop"]:
            items.append(my_item(s["key"], asked.get(s["key"], s["title"]), th, stops, deps, asked=s["key"] in asked))
            continue
        v, n = прогноз.samples(s, hist)
        pair = прогноз.spread(v) if v else None
        if x["live"] and out["step"] is None and not set(deps) & (left | {"вы"}):
            out["step"] = {"key": s["key"], "elapsed": elapsed, "p50": round(pair[0]) if pair else None, "over": False}
            if bg_est:
                pair = None if bg_est["over"] else (bg_est["p50"], bg_est["p85"])
                out["step"].update(elapsed=bg_est["elapsed"], over=bg_est["over"],
                                   p50=None if bg_est["over"] else round(bg_est["elapsed"] + bg_est["p50"]))       # «обычно N» — по прогонам
                if bg_est["over"]:
                    out["why"] = f"фон идёт {dur_text(bg_est['elapsed'])}, дольше всех прогонов (макс. {bg_est['max']} мин)"
            elif pair:
                pair = прогноз.remaining(v, elapsed)
                out["step"]["over"] = pair is None
        if pair is None:
            out["why"] = out["why"] or (f"мало данных: {s['key']} идёт дольше обычного" if v else f"мало данных: {s['who']} ({n})")
        else:
            out["basis"] = n if out["basis"] is None else min(out["basis"], n)
        items.append({**прогноз.item(s["key"], s["title"], "ag", *(pair or (None, None)), deps), "n": n})
    return admit()


def moment_text(t):
    return t.strftime("%Y-%m-%d %H:%M") if t else None


def plan_end(x):
    """Чем кончится план: закрытие, проверка или выдача."""
    if x.get("next") == "close":
        return "закрытие"
    return "выдача" if x["outside"] or x.get("next") == "admit" else "проверка"


def step_elapsed(live, plan):
    """Активные минуты идущего шага плана по строкам живых сессий: время
    берётся из строк live без bg — сессия отвечает; строки с bg — только если у плана других нет. Среди выбранных
    строк — минимум."""
    rows = [s for s in live if s["plan"] == plan]
    chosen = [s for s in rows if not s.get("bg")] or rows
    return min((s["step_minutes"] for s in chosen), default=0)


def forecasts(tasks, th, hist, stops, now, live, pipes=()):
    """Прогноз каждого плана в полосах «Нужно вам» и «Агент работает» (поле forecast) и очередь ваших действий на шкале.
    Простаивающий план («запустить») на шкалу и в очередь не ставится — только «через ~X после запуска».
    pipes — [(период или заказы, цепочка)]: те же правила и та же очередь."""
    rows = []

    def add(x, c, end):
        mine = [i for i in c["items"] if i["kind"] == "me"]
        agent = None if c["why"] else прогноз.total([(i["p50"], i["p85"]) for i in c["items"] if i["kind"] == "ag"])
        x["forecast"] = {"why": c["why"], "basis": c["basis"], "step": c["step"], "on_scale": False, "steps": len(c["items"]) - len(mine),
                         "minutes_p50": round(agent[0]) if agent else None, "minutes_p85": round(agent[1]) if agent else None,
                         "stops": len(mine), "mine": round(sum(i["p50"] for i in mine)), "end": end,
                         "eta_p50": None, "eta_p85": None, "need": None, "items": []}
        if x["lane_group"] != "start":
            rows.append({"x": x, "items": c["items"], "live": bool(x["live"] or x.get("queued")), "active": x.get("active") or ""})

    for x in tasks:
        if x["lane"] not in ("now", "running") or x["st"] == "бэклог":
            continue
        add(x, chain(x, th, hist, stops, step_elapsed(live, x["id"]), (x.get("bg") or {}).get("est")), plan_end(x))
    for x, c in pipes:
        if x["lane"] != "external":
            add(x, c, x["end"])
    queue = прогноз.schedule(rows, now, th.get("ночь", [22, 4]))
    for r in rows:
        f, first = r["x"]["forecast"], прогноз.need(r)
        f["on_scale"] = bool(r["out"]) or bool(r["x"].get("queued"))      # очередь сессии — строка с подписью без отрезка
        bg = r["x"].get("bg")
        run = next((i for i in r["out"] if i.get("state") == "run"), None) if bg else None
        if run:     # идущий шаг ждёт фоновую задачу: свой вид на шкале, от «сейчас» — прошлое шкала не рисует
            run["state"] = "bg"
        f["items"] = [item_json(i) for i in sorted(r["out"], key=lambda i: i["a"])] + [item_json(i) for i in r["todo"]]
        if bg and not run:      # и фон дольше всех прогонов: открытый отрезок, зависимые от него звенья и так без времени
            f["on_scale"], f["items"] = True, with_bg(f["items"], f["step"], bg, now)
        if r["out"] and not f["why"]:
            f["eta_p50"], f["eta_p85"] = (moment_text(t) for t in прогноз.finish(r))
        if first:
            f["need"] = {"at": moment_text(first[0]["ready"]), "p85": moment_text(first[1]), "text": first[0]["name"]}
        elif f["eta_p50"]:
            f["need"] = {"at": f["eta_p50"], "p85": f["eta_p85"], "text": f["end"]}
    return [{"id": r["x"]["id"], "p": r["x"]["p"], "t": r["x"]["t"], **item_json(i)} for r, i in sorted(queue, key=lambda c: c[1]["a"])]


def with_bg(items, step, bg, now):
    """Звенья плана с отрезком фона, которого в раскладке нет: у
    шага или проверки нет длительности — отрезок получает их звено; план стоит на вашем действии — фон отдельным звеном.
    Конец известен, только если фоновая задача одна и её срок есть по прогонам."""
    est = bg.get("est") or {}
    p50 = est.get("p50") if bg["n"] == 1 else None
    seg = {"state": "bg", "p50": max(1, round(p50)) if p50 else None, "n": est.get("n", 0) if p50 else 0, "ready": moment_text(now),
           "a": moment_text(now), "b": moment_text(now + dt.timedelta(minutes=max(1, p50))) if p50 else None, **({} if p50 else {"open": True})}
    key = step["key"] if step else "проверка"
    if any(i["key"] == key and i["state"] == "unknown" for i in items):
        return [{**i, **seg} if i["key"] == key else i for i in items]
    return [{"key": "фон", "name": "фоновая задача", **seg}, *items]


def item_json(i):
    """Звено для данных пульта; state «unknown» — время неизвестно: до него шаг без истории."""
    return {"key": i["key"], "name": i["name"], "state": i.get("state", "unknown"), "p50": round(i["p50"]) if i["p50"] else None,
            "n": i["n"], **{k: moment_text(i.get(k)) for k in ("ready", "a", "b")}}


def set_soon(x, th, now):
    """«Скоро понадобитесь»: агент работает, а вы нужны в ближайшие часы (порог «скоро_понадобитесь_часов»)."""
    need = (x["forecast"] or {}).get("need")
    if x["lane"] == "running" and need:
        at = dt.datetime.fromisoformat(need["at"])
        if at - now <= dt.timedelta(hours=th.get("скоро_понадобитесь_часов", 2)):
            x["lane"], x["lane_why"] = "soon", f"понадобитесь ≈{at:%H:%M}: {need['text']}"


# ── проект: здоровье, ведущий план, этап ───────────────────────────────────────────────────────────────────────
def health(P, mine):
    """Здоровье проекта, «нет следующего шага», устаревший бэклог. Бэклог на цвет не влияет (контракт пульт.js)."""
    plans = [x for x in mine if x["st"] != "бэклог"]
    P["backlog_stale"] = sum(1 for x in mine if x["st"] == "бэклог" and has(x, "stale"))
    red = any(has(x, "crit") for x in plans) or any(s["уровень"] == "crit" for s in P["sig"])
    yellow = any(has(x, "stale") or has(x, "warn") or
                 (waits(x) and x.get("wait_age") is not None and x["limit"] is not None and x["wait_age"] > x["limit"]) for x in plans) \
        or any(s["уровень"] == "warn" for s in P["sig"])
    P["health"] = "red" if red else "yellow" if yellow else "green" if active(P) else "grey"
    why = []
    if red:
        why.append("просрочка или срочный сигнал")
    if yellow:
        why.append("ждёт, стоит или срок скоро")
    if P["health"] == "grey":
        why.append("нет активности 30 дн.")
    P["health_why"] = why
    P["no_next"] = P["cycle"] and P["plans"] == 0 and P["backlog"] == 0


PHASES = ["план", "исполнение", "проверка", "закрытие"]
NOW = {"stop": "стоп", "admit": "допуск", "ready": "к проверке", "exec": "исполнение", "start": "к старту", "plan": "план"}
LEAD_KINDS = ["stop", "admit", "ready", "exec", "start", "plan"]
PRIORITY = {"P1": 1, "P2": 2, "P3": 3}


def lead_rank(x):
    """Ведущий план: сначала план с живой сессией (над ним агент работает сейчас), затем стоп, допуск, к проверке
    или закрытию, исполнение, к старту, план; при равенстве — выше приоритет. Стоп, обойдённый живым планом,
    остаётся счётчиком phase.also_stop."""
    return 0 if x.get("live") == "уверенно" else 1, LEAD_KINDS.index(lead_kind(x)), PRIORITY.get(x["pr"], 9)


def lead_kind(x):
    """Вид плана для «Сейчас»: сначала next (одно состояние с причинами и кнопкой), затем статус."""
    nxt = x.get("next")
    if nxt == "admit":
        return "admit"
    if nxt in ("verify", "close"):
        return "ready"
    return {"ждёт вас": "stop", "в работе": "exec", "утверждён": "start"}.get(x["st"], "plan")


def lead_and_stage(P, mine, cfg, errors=None):
    """«Сейчас», фаза схемы «Цикл работы» и этап проекта по профилю."""
    plans = [x for x in mine if x["st"] not in ("бэклог", "отложен")]
    lead = min(plans, key=lead_rank) if plans else None
    if lead:
        kind = lead_kind(lead)
        k, n = lead["step"]
        steps = f"{k}/{n}" if n else ""
        text = f"{NOW[kind]} {steps}".strip() if kind == "exec" else "к закрытию" if lead.get("next") == "close" else NOW[kind]
        P["now"] = {"kind": kind, "text": text, "task": lead["id"]}
        i = 0 if lead["st"] == "черновик" else 3 if lead.get("next") in ("close", "admit") else \
            2 if lead.get("next") == "verify" else 1
        text = PHASES[i] + (f" {steps}" if i == 1 and steps else "")
        stop = kind in ("stop", "admit")
        also = sum(1 for y in plans if y is not lead and lead_kind(y) in ("stop", "admit"))
        P["phase"] = {"i": i, "stop": stop, "text": text + (" · СТОП" if stop else ""), "task": lead["id"], "also_stop": also}
    else:
        P["now"] = {"kind": "quiet", "text": "тихо", "task": None}
        P["phase"] = None
    if P["prof"] == "A":
        pi = guarded(errors if errors is not None else [], P["n"], P["path"], "период", lambda: period_info(Path(P["path"]), cfg), None)
        if pi:
            P["stage"] = {"lane": "A", "name": "выгрузки" if pi["have"] < pi["need"] else "расчёт",
                          "detail": f"{pi['period']} · {pi['have']}/{pi['need']}"}
        else:
            P["stage"] = {"lane": "A", "name": "нет периода", "detail": None}
    elif P["prof"] == "C":
        name = "готово" if not lead else {"черновик": "черновик", "ждёт вас": "согласование"}.get(lead["st"], "в работе")
        P["stage"] = {"lane": "C", "name": name, "detail": None}
    elif P["cycle"]:
        name = "разработка" if plans else "сопровождение" if active(P) else "пауза"
        P["stage"] = {"lane": "B", "name": name, "detail": None}
    else:
        P["stage"] = {"lane": "—", "name": "активен" if active(P) else "спит", "detail": None}


# ── конвейер периода ───────────────────────────────────────────────────────────────────────────────────────────
# Настройка «конвейеры»: {"<проект>": {"папка": "Периоды", "этапы": [["<этап>", "<признак>"], …]}}. Период — подпапка
# ГГГГ-ММ; этап пройден, если в папке периода есть файл по маске-признаку (пустой признак — пройден всегда).
def next_period(period):
    y, m = int(period[:4]), int(period[5:])
    return f"{y + (m == 12)}-{m % 12 + 1:02d}"


def stage_done(pd: Path, mask: str):
    return True if not mask else any(f.is_file() for f in pd.glob(mask))


def conveyor(proj: Path, spec: dict, period: str):
    pd = proj / spec.get("папка", "Периоды") / period
    stages = spec.get("этапы", [])
    if not all(isinstance(e, (list, tuple)) and len(e) == 2 for e in stages):
        raise ValueError("этап конвейера — пара [название, маска файла]")
    names = [str(e[0]) for e in stages]
    done = [stage_done(pd, str(e[1])) for e in stages]
    cur = len(done) if all(done) else done.index(False)
    nxt = next_period(period)
    nxt_open = (pd.parent / nxt).exists()
    text = "закрыт" if cur == len(done) else names[cur]
    detail = f"этапы {sum(done)}/{len(done)} · {nxt} {'открыт' if nxt_open else 'не открыт'}"
    return {"period": period, "steps": names, "done": done, "cur": cur, "text": text, "detail": detail}


def conveyors(proj: Path, spec):
    """Открытые конвейеры: последний период и прошлые, у которых пройдены не все этапы."""
    if not isinstance(spec, dict) or not spec.get("этапы"):
        return []
    per = inside(proj, spec.get("папка", "Периоды"))
    if not per:
        raise ValueError("папка периодов вне папки проекта")
    ps = sorted(q.name for q in per.iterdir() if q.is_dir() and re.match(r"^\d{4}-\d{2}$", q.name)) \
        if per.exists() else []
    out = []
    for i, period in enumerate(ps):
        c = conveyor(proj, spec, period)
        if i == len(ps) - 1 or c["cur"] < len(c["done"]):
            out.append(c)
    return out


# ── плитка сервера ─────────────────────────────────────────────────────────────────────────────────────────────
# Настройка «сервер»: {"файл": "<путь к JSON состояния сервера>", "пороги": {disk_warn, disk_crit, commit_warn, commit_crit}}.
# Файл пишет свой монитор сервера (раз в час и т. п.); формат — README, пример — demo/_сервер.json. Относительный путь —
# от папки проектов.
SERVER_THRESHOLDS = {"disk_warn": 10, "disk_crit": 5, "commit_warn": 85, "commit_crit": 90}


def level(value, warn, crit, low_is_bad):
    if low_is_bad:
        return "crit" if value < crit else "warn" if value < warn else "ok"
    return "crit" if value >= crit else "warn" if value >= warn else "ok"


def server_history(rows, days):
    """Тренды 30 дней из «истории» файла: последнее значение за день; дня нет — null."""
    disk, com = {}, {}
    for r in rows if isinstance(rows, list) else []:
        d = str((r or {}).get("дата") or "")[:10]
        try:
            disk[d], com[d] = float(r["диск_свободно_гб"]), round(float(r["commit_процент"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not disk:
        return None
    return {"days": [d.isoformat() for d in days], "disk_free_gb": [disk.get(d.isoformat()) for d in days],
            "commit_pct": [com.get(d.isoformat()) for d in days]}


def server_tile(root: Path, spec, days):
    """Плитка сервера из файла состояния (контракт Server в пульт.js); нет настройки, файла или чисел — None."""
    if not isinstance(spec, dict) or not spec.get("файл"):
        return None
    f = Path(spec["файл"])
    f = f if f.is_absolute() else root / f
    m = load_json(f)
    if m is None:
        if f.exists():
            raise ValueError(f"не JSON: {f.name}")
        return None
    disk, ram, com = m.get("диск") or {}, m.get("озу") or {}, m.get("commit") or {}
    free, pct = disk.get("свободно_гб"), com.get("процент")
    if pct is None and com.get("занято_гб") is not None and com.get("предел_гб"):
        pct = round(100 * com["занято_гб"] / com["предел_гб"])
    if not isinstance(free, (int, float)) or not isinstance(pct, (int, float)):
        raise ValueError("нет чисел: диск.свободно_гб и commit.процент")
    t = {**SERVER_THRESHOLDS, **(spec.get("пороги") or {})}
    name, mark = str(m.get("имя") or "Сервер"), str(disk.get("метка") or "")
    disk_lvl = level(free, t["disk_warn"], t["disk_crit"], low_is_bad=True)
    com_lvl = level(pct, t["commit_warn"], t["commit_crit"], low_is_bad=False)
    bak = m.get("бэкап") if isinstance(m.get("бэкап"), dict) else {}
    backup = bak.get("изменён") if bak.get("есть") else None
    why = []
    if disk_lvl != "ok":
        why.append({"kind": disk_lvl, "text": f"диск {mark}: свободно {free} ГБ".replace("диск :", "диск:")})
    if com_lvl != "ok":
        why.append({"kind": com_lvl, "text": f"commit памяти {pct} %"})
    if not backup:
        why.append({"kind": "crit", "text": "бэкапа нет"})
    if m.get("ожидает_перезагрузки"):
        why.append({"kind": "warn", "text": "ждёт перезагрузки после обновлений"})
    if m.get("аварийных_14д"):
        why.append({"kind": "warn", "text": f"аварийных перезагрузок за 14 дней: {m['аварийных_14д']}"})
    return {"name": name, "checked": m.get("замер"), "file": str(f), "thresholds": t,
            "disk": {"free_gb": free, "total_gb": disk.get("всего_гб"), "mark": mark, "level": disk_lvl},
            "ram": {"free_gb": ram.get("свободно_гб"), "total_gb": ram.get("всего_гб")},
            "commit": {"used_gb": com.get("занято_гб"), "total_gb": com.get("предел_гб"), "pct": pct, "level": com_lvl},
            "sessions": [{"user": x.get("пользователь"), "gb": x.get("гб")} for x in m.get("сеансы", [])
                         if isinstance(x, dict) and x.get("пользователь")],
            "top": [{"name": x.get("имя"), "n": x.get("n"), "gb": x.get("гб")} for x in m.get("топ", [])
                    if isinstance(x, dict) and x.get("имя")],
            "boot": m.get("загрузка"), "reboot_pending": bool(m.get("ожидает_перезагрузки")),
            "crashes_14d": m.get("аварийных_14д") or 0,
            "backup": {"last": backup, "level": "ok" if backup else "crit"},
            "history": server_history(m.get("история"), days),
            "level": "crit" if any(w["kind"] == "crit" for w in why) else "warn" if why else "ok", "why": why}


# ── окна VS Code ───────────────────────────────────────────────────────────────────────────────────────────────
def vscode_storage():
    """workspaceStorage VS Code по ОС: там видно, когда окно последний раз работало."""
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Code/User/workspaceStorage"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Code/User/workspaceStorage"
    return Path.home() / ".config/Code/User/workspaceStorage"


def workspace_use(storage: Path):
    """Когда окно workspace последний раз работало: папка на окно, в ней workspace.json со ссылкой на
    .code-workspace — время последней записи в папке. Ключ — путь в нижнем регистре."""
    used = {}
    for d in storage.iterdir() if storage.is_dir() else []:
        meta = load_json(d / "workspace.json")
        uri = meta.get("workspace") if isinstance(meta, dict) else None
        if not isinstance(uri, str) or not uri.startswith("file://"):
            continue
        raw = unquote(uri[len("file://"):])
        key = str(Path(raw[1:] if re.match(r"^/[A-Za-z]:", raw) else raw)).casefold()
        try:
            stamp = max(f.stat().st_mtime for f in d.iterdir())
        except (OSError, ValueError):
            continue
        used[key] = max(used.get(key, 0), stamp)
    return used


def workspaces(root: Path, storage: Path):
    """Все *.code-workspace в папке проектов и папках проектов: сначала недавно открытые, затем по имени."""
    used = workspace_use(storage)
    files = list(root.glob("*.code-workspace")) + list(root.glob("*/*.code-workspace"))
    ws = []
    for f in files:
        stamp = used.get(str(f).casefold())
        ws.append({"name": f.stem, "path": str(f), "folder": "" if f.parent == root else f.parent.name,
                   "used": dt.datetime.fromtimestamp(stamp).strftime("%Y-%m-%dT%H:%M") if stamp else None})
    ws.sort(key=lambda w: w["path"].casefold())
    ws.sort(key=lambda w: w["used"] or "", reverse=True)     # устойчивая: без used — в конце, по пути
    names = [w["name"] for w in ws]
    for w in ws:
        unique = names.count(w["name"]) == 1 or w["folder"] in ("", w["name"])
        w["label"] = w["name"] if unique else f"{w['name']} ({w['folder']})"
    return ws


def project_workspace(ws, name):
    """Своё окно проекта: одноимённый workspace в его папке, иначе первый в ней."""
    own = [w for w in ws if w["folder"] == name]
    return next((w["path"] for w in own if w["name"] == name), own[0]["path"] if own else None)




def plural(n, one, few, many):
    m = abs(n) % 100
    return many if 10 < m < 20 else one if m % 10 == 1 else few if 2 <= m % 10 <= 4 else many
# ── история технического долга ─────────────────────────────────────────────────────────────────────────────────
DEBT_KEEP_WEEKS = 52        # сколько недель хранит файл истории (показ — «долг.недель» в настройках)
DEBT_FILE = "долг-недели.json"


def debt_history_file(state):
    """Файл недельной истории долга в папке состояния монитора; без папки — истории нет."""
    return Path(state) / DEBT_FILE if state else None


def load_debt_weeks(f: Path):
    """Недели из файла истории; битый файл — ValueError (чтение покажет ошибку данных, запись файл не тронет)."""
    try:
        weeks = json.loads(read(f))["недели"]
    except (KeyError, TypeError) as e:
        raise ValueError(f"{e.__class__.__name__}: {e}") from e
    if not isinstance(weeks, list):
        raise ValueError("«недели» — не список")
    return weeks


def good_week(w):
    """Запись истории годится: неделя датой, у каждого долга есть проект, задача, цена и дата."""
    items = w.get("долги", []) if isinstance(w, dict) else None
    return isinstance(w, dict) and date_or_none(w.get("неделя")) is not None and isinstance(items, list) and \
        all(isinstance(i, dict) and {"p", "t", "price", "due"} <= i.keys() for i in items)


def read_debt_history(f, errors):
    """История долга для хода; битый файл и негодные записи — ошибка данных «долг», а не тихий пропуск."""
    if f is None or not f.exists():
        return []
    try:
        weeks = load_debt_weeks(f)
    except ValueError as e:
        data_error(errors, "долг", "монитор", f, f"история долга: {e}")
        return []
    good = [w for w in weeks if good_week(w)]
    if len(good) < len(weeks):
        data_error(errors, "долг", "монитор", f, f"история долга: негодных записей {len(weeks) - len(good)}")
    return good


def debt_week_entry(summary, monday: dt.date):
    """Запись недели для истории: счёт и список долгов (ключи для +a/−b)."""
    return {"неделя": monday.isoformat(), "индекс": summary["index"], "долгов": summary["count"],
            "просрочено": summary["overdue"],
            "долги": [{"p": i["p"], "t": i["t"], "price": i["price"], "due": i["due"]} for i in summary["items"]]}


def debt_moves(prev, now):
    """+a/−b против прошлой недели по ключу «проект · задача»; ушедший и появившийся долг с тем же проектом, ценой
    и датой — переезд или переименование, не погашение."""
    def by_title(items):
        return {f"{i['p']} · {i['t']}": i for i in items}
    pk, nk = by_title(prev), by_title(now)
    added = [i for key, i in nk.items() if key not in pk]
    gone = [i for key, i in pk.items() if key not in nk]
    pool = Counter(debt_key(i["p"], i) for i in gone)
    moved = 0
    for i in added:
        if pool[debt_key(i["p"], i)] > 0:
            pool[debt_key(i["p"], i)] -= 1
            moved += 1
    return len(added) - moved, len(gone) - moved


def debt_tile(summary, history, today: dt.date, th):
    """Индикатор долга: ход по неделям, +a/−b, стрелка и уровень. Уровень: crit — просрочен долг
    цены «в»; ok — просроченных нет и индекс не рос две последние недели (сколько истории есть); иначе warn."""
    monday = today - dt.timedelta(days=today.weekday())
    entry = debt_week_entry(summary, monday)
    past = sorted((w for w in history if w["неделя"] < entry["неделя"]), key=lambda w: w["неделя"])
    series = past + [entry]
    prev = past[-1] if past else None
    added, gone = debt_moves(prev.get("долги") or [], entry["долги"]) if prev else (0, 0)
    idx = [w.get("индекс") or 0 for w in series]
    arrow = "" if not prev else "↑" if idx[-1] > idx[-2] else "↓" if idx[-1] < idx[-2] else "→"
    grew = any(b > a for a, b in zip(idx[-3:], idx[-3:][1:]))
    level = "crit" if summary["overdue_high"] else "ok" if not summary["overdue"] and not grew else "warn"
    shown = (th.get("долг") or {}).get("недель", 12)
    tile = {**summary, "added": added, "gone": gone, "arrow": arrow, "level": level}
    return {**tile, "line": debt_line(tile), "snapshot": entry,
            "weeks": [{"week": w["неделя"], "index": w.get("индекс") or 0, "count": w.get("долгов") or 0,
                       "overdue": w.get("просрочено") or 0} for w in series][-shown:]}


def save_debt_week(f: Path, entry):
    """Запись недели в историю: та же неделя перезаписывается, хранится DEBT_KEEP_WEEKS последних. Битый файл не
    перезаписывается (ValueError): иначе пропала бы вся история."""
    weeks = load_debt_weeks(f) if f.exists() else []
    if not all(good_week(w) for w in weeks):
        raise ValueError("в истории негодные записи — файл не перезаписан")
    weeks = sorted([w for w in weeks if isinstance(w, dict) and w.get("неделя") != entry["неделя"]] + [entry],
                   key=lambda w: w["неделя"])[-DEBT_KEEP_WEEKS:]
    f.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(f, json.dumps({"недели": weeks}, ensure_ascii=False, indent=1))


def save_debt_week_safe(f, entry, quiet=False):
    """Сбой записи истории не роняет сборку пульта — только строка в stderr."""
    try:
        save_debt_week(Path(f), entry)
    except (OSError, ValueError, TypeError) as e:
        if not quiet:
            print(f"история долга не записана: {e}", file=sys.stderr)

# ── сборка ─────────────────────────────────────────────────────────────────────────────────────────────────────
def count(projects, tasks, th, server=None):
    """Шкалы шапки. «Нужно вам» (attention) — только ваши действия: задачи полосы «Нужно вам сейчас» и критичные
    сигналы. Остальное с причинами внимания — warnings: задачи вне полосы, некритичные сигналы, строки плитки сервера."""
    sigs = sum(len(P["sig"]) for P in projects)
    crit = sum(1 for P in projects for s in P["sig"] if s["уровень"] == "crit")
    now = sum(1 for x in tasks if x.get("lane") == "now")
    off = sum(1 for x in tasks if x.get("lane") != "now" and any(has(x, k) for k in ATTENTION))
    return {
        "attention": now + crit,
        "warnings": off + sigs - crit + (len(server["why"]) if server else 0),
        "overdue": sum(1 for x in tasks if has(x, "crit")),
        "wait": sum(1 for x in tasks if has(x, "wait")),       # «ждёт вас», «в работе» с `ждёт:` и черновики
        "ready": sum(1 for x in tasks if has(x, "ready")),     # к проверке и к закрытию; допуск и «ждёт» — в wait
        "soon": sum(1 for x in tasks if has(x, "warn")),
        "stale": sum(1 for x in tasks if x["st"] != "бэклог" and has(x, "stale")),
        "signals": sigs,
        "work": sum(1 for x in tasks if x["st"] == "в работе"),
        "p1": sum(1 for x in tasks if x["pr"] == "P1" and x["st"] in ("в работе", "ждёт вас", "утверждён")),
        "p1_limit": th["лимит_P1"],
        "backlog": sum(1 for x in tasks if x["st"] == "бэклог"),
        "backlog_stale": sum(P["backlog_stale"] for P in projects),
        "no_due": sum(1 for x in tasks if x["st"] != "бэклог" and not x["due"]),
    }


def journals_dir(th, claude_projects=None):
    """Папка журналов сессий Claude Code: аргумент сборки, настройка «журналы» или папка по умолчанию."""
    if claude_projects:
        return Path(claude_projects)
    f = th.get("журналы")
    return Path(os.path.expanduser(f)) if f else claude_projects_dir()


def default_session_dbs():
    """Базы Codex и OpenCode на своих местах по умолчанию (одинаковых в Windows, macOS и Linux), если они есть:
    Codex — `$CODEX_HOME` или `~/.codex`, файл `state_<N>.sqlite` с наибольшим N; OpenCode — `$XDG_DATA_HOME`
    или `~/.local/share`, `opencode/opencode.db`. Нет базы — обвязка не установлена, ключа нет."""
    out = {}
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    num = lambda f: int(re.sub(r"\D", "", f.stem) or 0)                    # noqa: E731
    states = sorted(codex.glob("state_*.sqlite"), key=num) if codex.is_dir() else []
    if states:
        out["codex"] = states[-1]
    oc = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "opencode" / "opencode.db"
    if oc.is_file():
        out["opencode"] = oc
    return out


def session_dbs(th, root: Path, demo=False):
    """(codex, opencode) для панели «Сессии». Путь из настройки `панель_сессий` — как задан: нет файла — ошибка данных
    панели; относительный путь — от папки проектов (так задаёт демо). Без настройки — место по умолчанию, у демо — нет."""
    cfg = th.get("панель_сессий") or {}
    found = {} if demo else default_session_dbs()
    res = []
    for k in ("codex", "opencode"):
        v = cfg.get(k)
        if v:
            p = Path(os.path.expanduser(v))
            res.append(p if p.is_absolute() else root / p)
        else:
            res.append(found.get(k))
    return tuple(res)


def build(root: Path, th: dict, today: dt.date = None, *, demo=False, git=None, commands=None, claude_projects=None,
          state=None, now=None):
    """Данные пульта v2 (контракт — комментарий в начале пульт/пульт.js). state — папка состояния монитора (кэш дат
    ожидания, указатель сессий планов, история долга); без неё — всё на одну сборку. now — «сейчас» сборки:
    по умолчанию текущее время, а у сборки за другой день (демо, тесты, --today) — полдень того дня."""
    demo_data = load_json(root / DEMO_FILE) if demo else None
    demo_data = demo_data if isinstance(demo_data, dict) else None
    if demo_data:
        today = today or date_or_none(demo_data.get("сегодня"))
        git = git or demo_git(demo_data)
        sess = Counter({(p, d): n for p, days_ in demo_data.get("сессии", {}).items() for d, n in days_.items()})
        logs = Path(claude_projects) if claude_projects else None     # журналы демо подставляет main
        scope = None
    else:
        git = git or real_git
        logs = journals_dir(th, claude_projects)
        # общая папка журналов Claude Code — только сессии из папки проектов; своя папка (настройка, тесты) — целиком
        scope = None if claude_projects or th.get("журналы") else root
        sess = sessions_by_day(root, logs)
    today = today or dt.date.today()
    now = now or (dt.datetime.now() if today == dt.date.today() else dt.datetime.combine(today, dt.time(12)))
    skip = set(th.get("не_показывать", []))
    days = [today - dt.timedelta(days=29 - i) for i in range(30)]
    storage = Path(th["vscode_storage"]) if th.get("vscode_storage") else vscode_storage()
    ws = workspaces(root, storage)
    projects, tasks, errors, cfgs = [], [], [], {}
    past = []                               # шаги всех планов, и закрытых, — история длительностей
    known = set()                           # ключи всех планов на диске, и закрытых — по ним узнаётся план сессии
    known_files = {}                        # ключ плана → файл: заголовок закрытого плана для панели «Сессии»
    wcache = load_wait_cache(state)         # даты ожидания по хешу файла плана
    for proj in sorted(p for p in root.iterdir() if p.is_dir()):
        name = proj.name
        if name.startswith((".", "_")) or name in skip:
            continue
        cfg = cfgs[name] = cycle_config(proj)
        status = git(proj, "status", "--porcelain")
        P = {"n": name, "path": str(proj), "prof": (cfg or {}).get("профиль"), "cycle": bool(cfg),
             "personal": name in th.get("личные", []), "git": status is not None,
             "commit": git(proj, "log", "-1", "--format=%cs") or None, "activity": activity(proj, days, git, sess),
             "dirty": None if status is None else len([l for l in status.splitlines() if l.strip()]),
             "plans": 0, "backlog": 0, "backlog_stale": 0, "sig": signals(proj) if cfg else [], "files": {},
             "commands": read_commands(proj / "_Служебное" / "команды.json", name, errors),
             "workspace": project_workspace(ws, name)}
        if (proj / "CLAUDE.md").exists():
            P["files"]["claude"] = str(proj / "CLAUDE.md")
        if cfg:
            pd = inside(proj, cfg.get("планы", "_Служебное/Планы"))
            for f in sorted(pd.glob("*.md")) if pd and pd.exists() else []:
                known.add(f"{name}/{f.stem}")
                known_files[f"{name}/{f.stem}"] = f
                past += guarded(errors, name, f, "шаги плана", lambda: прогноз.steps(read(f)), [])
                x = guarded(errors, name, f, "план", lambda: read_plan(proj, f, git, errors, wcache), None)
                if x:
                    tasks.append(x)
                    P["plans"] += 1
            bl = inside(proj, cfg.get("бэклог", "_Служебное/Бэклог.md"))
            if bl and bl.exists():
                P["files"]["backlog"] = str(bl)
                rows = guarded(errors, name, bl, "бэклог", lambda: backlog_tasks(name, bl, errors), [])
                tasks.extend(rows)
                P["backlog"] = len(rows)
        projects.append(P)
    for x in tasks:
        raw = x.pop("debt_raw", "")
        x["debt_marked"] = bool((raw or "").strip())      # «—» — решено «не долг»; пусто — не размечено
        d = debt_of(raw, today, errors, x["p"], Path(x["file"]), x["t"])
        x["debt"], x["debt_bad"] = d or None, d is False
    mark_debt_dups(tasks)
    save_wait_cache(state, {k: v for k, v in wcache.items() if Path(k).exists()})
    live = guarded(errors, "монитор", HERE, "живые сессии", lambda: live_sessions(
        root, th, now, known, {x["id"]: bool(x.get("ready")) for x in tasks if x["st"] != "бэклог"}, logs, scope), [])
    by_plan, stops, runs, records = guarded(errors, "монитор", HERE, "сессии планов",
                                            lambda: plan_sessions(root, logs, state, known, scope), ({}, [], [], {}))
    match_live(live, tasks, by_plan)
    for s in live:
        if s.get("bg"):
            s["bg"]["est"] = bg_estimate(s["bg"], runs, now)
    commits = {P["n"]: plan_commits(Path(P["path"]), git, today) if P["plans"] else [] for P in projects}
    slugs = {}
    for k in known:
        p, name = k.split("/", 1)
        slugs.setdefault(p, set()).add(сессии_планов.slug(name))
    for x in tasks:
        if x["st"] != "бэклог":
            slug = сессии_планов.slug(x["id"].split("/", 1)[1])
            set_sessions(x, by_plan.get(x["id"], []), own_commits(slug, commits[x["p"]], slugs[x["p"]]), days, live, now)
    mark_queued(tasks, live, now, (th.get("живые") or {}).get("фон_часов"))
    for x in tasks:
        x["reasons"] = task_reasons(x, today, th)
        if bg_over(x):
            x["reasons"].append({"kind": "warn", "text": "фон дольше обычного — проверьте, не завис ли"})
        task_action(x, th)
        set_lane(x, th)
        x["forecast"] = None
    queue = guarded(errors, "монитор", HERE, "прогноз",
                    lambda: forecasts(tasks, th, прогноз.history(past), stops, now, live), [])
    for x in tasks:
        set_soon(x, th, now)
        x.pop("plan_steps", None)
    for P in projects:
        mine = [x for x in tasks if x["p"] == P["n"]]
        health(P, mine)
        lead_and_stage(P, mine, cfgs.get(P["n"]), errors)
        spec = th.get("конвейеры", {}).get(P["n"])
        P["conveyors"] = guarded(errors, P["n"], P["path"], "конвейер", lambda: conveyors(Path(P["path"]), spec), [])
    server = guarded(errors, "сервер", (th.get("сервер") or {}).get("файл", ""), "плитка сервера",
                     lambda: server_tile(root, th.get("сервер"), days), None)
    hist_file = root / "_долг-недели.json" if demo_data else debt_history_file(state)
    # данные панели «Сессии» — своим файлом рядом с данными монитора (write); сбой — ошибка данных, монитор собирается
    codex_db, opencode_db = session_dbs(th, root, bool(demo_data))
    panel = guarded(errors, "монитор", HERE / "сессии_панели.py", "панель сессий",
                    lambda: сессии_панели.собрать(records, known_files, tasks, live, now, root,
                                                  codex_db=codex_db, opencode_db=opencode_db), None)
    return {"v": 2, "generated": (now if today == dt.date.today() else dt.datetime.now()).strftime("%Y-%m-%d %H:%M"),
            "today": today.isoformat(), "now": now.strftime("%Y-%m-%d %H:%M"),
            "demo": bool(demo_data), "root": str(root), "thresholds": th, "counts": count(projects, tasks, th, server),
            "server": server,
            "commands": read_commands(Path(commands) if commands else HERE / "команды.json", "", errors),
            "projects": projects, "tasks": tasks, "live": live, "queue": queue, "pipelines": [],
            "live_hint": None if (th.get("живые") or {}).get("старты") else LIVE_HINT,
            "errors": errors, "workspaces": ws,
            "debt": debt_tile(debt_summary(tasks), read_debt_history(hist_file, errors), today, th),
            "_сессии_панели": panel}


# ── вывод ──────────────────────────────────────────────────────────────────────────────────────────────────────
def attention(data):
    """«Нужно вам» для --json: задачи полосы «Нужно вам сейчас» и критичные сигналы. Порядок — разблокируемых шагов
    на минуту действия, при равенстве — порядок причин, приоритет, срок."""
    att = []
    for x in data["tasks"]:
        if x.get("lane") != "now":
            continue
        rs = [r for r in x["reasons"] if r["kind"] in ATTENTION]
        texts = [r["text"] for r in rs] or [x.get("lane_why") or "запустить"]
        att.append({"проект": x["p"], "задача": x["t"], "статус": x["st"], "приоритет": x["pr"], "срок": x["due"],
                    "причины": texts, "действие": x.get("action"), "минут": x.get("minutes"),
                    "разблокирует": x.get("unblock"), "файл": x["file"],
                    "_s": -(x.get("score") or 0), "_r": min((ATTENTION.index(r["kind"]) for r in rs), default=len(ATTENTION))})
    for P in data["projects"]:
        for sg in P["sig"]:
            if sg["уровень"] == "crit":
                att.append({"проект": P["n"], "задача": sg["текст"], "статус": "сигнал", "приоритет": None, "срок": sg.get("дата"),
                            "причины": ["сигнал автомата"], "действие": None, "минут": None, "разблокирует": None,
                            "файл": None, "_s": 0, "_r": -1})
    att.sort(key=lambda r: (r["_s"], r["_r"], r["приоритет"] or "P9", r["срок"] or "9999"))
    for r in att:
        r.pop("_r")
        r.pop("_s")
    return att


def script_json(data):
    """JSON для вставки в <script>: «<» как \\u003c, чтобы данные не закрыли тег и не открыли комментарий."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def write_atomic(f: Path, text: str):
    """Запись через временный файл: вкладка следит за файлом и не должна прочитать его наполовину,
    а пересборки из нескольких окон могут идти одновременно."""
    tmp = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    for _ in range(20):                          # Windows: файл, который сейчас читают или пишут, не заменяется
        try:
            os.replace(tmp, f)
            return
        except PermissionError:
            time.sleep(0.1)
    tmp.unlink(missing_ok=True)
    raise PermissionError(f"не удалось заменить {f}")


def render_html(data) -> str:
    """Браузерный монитор: шаблон.html + пульт.css + пульт.js + данные."""
    parts = {"CSS": read(HERE / "пульт.css"), "JS": read(HERE / "пульт.js"), "DATA": script_json(data)}
    return re.sub(r"/\*(CSS|JS|DATA)\*/", lambda m: parts[m.group(1)], read(HERE / "шаблон.html"))


def write(out: Path, data):
    """Пишет в папку out пульт-данные.json, сессии-данные.json (панель «Сессии») и пульт.html (если рядом есть шаблон)."""
    out.mkdir(parents=True, exist_ok=True)
    data = dict(data)
    panel = data.pop("_сессии_панели", None)
    write_atomic(out / "пульт-данные.json", json.dumps(data, ensure_ascii=False, indent=1))
    if panel is not None:
        write_atomic(out / "сессии-данные.json", json.dumps(panel, ensure_ascii=False, indent=1))
    if all((HERE / n).exists() for n in ("шаблон.html", "пульт.css", "пульт.js")):
        write_atomic(out / "пульт.html", render_html(data))


def debt_line(t):
    """Строка индикатора, как на мониторе: «Долг: N · просрочен K · за неделю +a/−b ↑»."""
    return f"Долг: {t['count']} · просрочен {t['overdue']}" + \
        (f" · за неделю +{t['added']}/−{t['gone']} {t['arrow']}" if t["arrow"] else "")


def demo_journals(root: Path, out: Path):
    """Журналы сессий демо (`demo/_журналы`) с подстановкой `{demo}` — пути к папке демо — в папку состояния:
    в журналах Claude Code пути абсолютные, а папка демо у каждого своя. Нет журналов — None."""
    src = root / "_журналы"
    if not src.is_dir():
        return None
    dst = out / "демо-журналы"
    path = json.dumps(str(root.resolve()))[1:-1]          # путь, как он записан внутри строки JSON
    for f in src.rglob("*.jsonl"):
        g = dst / f.relative_to(src)
        g.parent.mkdir(parents=True, exist_ok=True)
        text = read(f).replace("{demo}", path)
        if not g.exists() or read(g) != text:
            write_atomic(g, text)
        os.utime(g)                     # фон ищется в журналах моложе «фон_часов» по времени файла — демо всегда свежее
    return dst


def demo_bases(root: Path, out: Path):
    """Базы Codex и OpenCode демо из `demo/_обвязки.json` — в папку состояния: sqlite в репозиторий не кладём, путь к
    папке демо подставляется вместо `{demo}`, как в журналах, время «@ГГГГ-ММ-ДДTЧЧ:ММ:СС» — местное. Нет файла — {}."""
    import sqlite3
    src = load_json(root / "_обвязки.json")
    if not isinstance(src, dict):
        return {}
    path = str(root.resolve()).replace("\\", "/")

    def fix(v):
        """`{demo}` — путь к папке демо; «@ISO» — местное время в миллисекундах (базы хранят время так)."""
        if isinstance(v, str) and v.startswith("@"):
            return int(dt.datetime.fromisoformat(v[1:]).timestamp() * 1000)
        return v.replace("{demo}", path) if isinstance(v, str) else v
    dst = out / "демо-базы"
    dst.mkdir(parents=True, exist_ok=True)
    res = {}
    for key, name, tables in (("codex", "codex.sqlite", ("threads",)),
                              ("opencode", "opencode.db", ("session_v2", "session_message"))):
        if key not in src:
            continue
        f = dst / name
        f.unlink(missing_ok=True)
        con = sqlite3.connect(f)
        try:
            for t in tables:
                rows = src[key][t]
                cols = list(rows[0]) if rows else ["id"]
                con.execute(f"create table {t} ({', '.join(cols)})")
                con.executemany(f"insert into {t} values ({', '.join('?' * len(cols))})",
                                [[fix(r.get(c)) for c in cols] for r in rows])
            con.commit()
        finally:
            con.close()
        res[key] = str(f)
    return res


def prepare_demo(root: Path, out: Path, th):
    """Входы сборки демо в папке состояния out: журналы сессий и базы обвязок. → (настройки, папка журналов)."""
    logs = demo_journals(root, out)
    th = {**th, "панель_сессий": {**(th.get("панель_сессий") or {}), **demo_bases(root, out)}}
    return th, logs


def main():
    ap = argparse.ArgumentParser(description="Сборщик монитора проектов «Цикл-Про»")
    ap.add_argument("--root", default=str(HERE.parent / "demo"), help="папка проектов (по умолчанию — демо)")
    ap.add_argument("--out", required=True, help="папка для пульт-данные.json, пульт.html и состояния монитора")
    ap.add_argument("--config", default=None, help="JSON с настройками монитора поверх пороги.json")
    ap.add_argument("--commands", default=None, help="JSON с общими командами вместо пульт/команды.json")
    ap.add_argument("--demo", action="store_true", help="папка проектов — демо (_активность.json, _настройки.json)")
    ap.add_argument("--today", default=None)
    ap.add_argument("--json", action="store_true", help="напечатать задачи «Нужно вам»")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    root, out = Path(a.root), Path(a.out)
    demo = is_demo(root, a.demo)
    out.mkdir(parents=True, exist_ok=True)
    th = load_config(root, a.config, demo)
    th, logs = prepare_demo(root, out, th) if demo else (th, None)
    data = build(root, th, date_or_none(a.today), demo=demo, commands=a.commands, claude_projects=logs, state=out)
    snapshot = data["debt"].pop("snapshot")      # запись истории, в данные монитора не идёт
    write(out, data)
    if not demo and not a.today:                 # сборка демо и за другой день историю не пишет
        save_debt_week_safe(debt_history_file(out), snapshot, quiet=a.quiet)
    if a.json:
        print(json.dumps({"требует_внимания": attention(data), "требует_внимания_число": data["counts"]["attention"],
                          "долг": data["debt"]["line"]}, ensure_ascii=False, indent=1))
    elif not a.quiet:
        print(f"Монитор: {out} · проектов {len(data['projects'])}, задач {len(data['tasks'])}, "
              f"ошибок данных {len(data['errors'])}")


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("Монитору нужен Python 3.10 или новее, запущен " + sys.version.split()[0])
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    main()
