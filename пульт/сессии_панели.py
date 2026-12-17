# -*- coding: utf-8 -*-
"""Данные панели «Сессии» в VS Code — `сессии-данные.json` в папке данных монитора.

Собирает `собрать.py` тем же прогоном, что пульт: сессии Claude — из указателя `сессии_планов.index()` (журналы второй раз
не читаются), Codex и OpenCode — из их баз (`сессии_обвязок`). Формат — `сессии-данные-формат.md`.
Окно — 30 дней по последней активности плюс все сессии открытых планов.
"""
import datetime as dt
import re
from pathlib import Path

import сессии_планов
import сессии_обвязок

HERE = Path(__file__).resolve().parent
ВЕРСИЯ = 1
ДНЕЙ = 30
CLOSED = "закрыт"


def цены(модель, токены):
    """$ первого сообщения после продолжения (кэш жив, кэш истёк). Цен моделей публичная версия не ведёт — (None, None):
    панель показывает размер контекста без цены."""
    return None, None


def местное(ts):
    """ISO из журнала (UTC с Z) → местное время без пояса; пусто или битое — None."""
    try:
        return сессии_планов.moment(ts).astimezone().replace(tzinfo=None).isoformat(timespec="seconds") if ts else None
    except (ValueError, TypeError, AttributeError):
        return None


def проект_папки(cwd, root: Path):
    """Первая папка под корнем проектов; вне его или сам корень — None (узел «прочее»)."""
    if not cwd:
        return None
    try:
        parts = Path(cwd).resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return None
    return parts[0] if parts else None


def шапка_плана(f: Path):
    """(заголовок, статус) закрытого или неизвестного пульту плана из файла; нет файла — (None, None)."""
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None
    title = re.search(r"(?m)^#\s+(.+)$", text)
    st = re.search(r"(?m)^статус:\s*(.+?)\s*$", text.split("\n---", 1)[0])
    return (title.group(1).strip() if title else None), (st.group(1).strip() if st else None)


def claude_сессия(sid, rec, known, root, live):
    ctx = rec.get("ctx")
    c = None
    if ctx and ctx.get("токены"):
        кэш, без = цены(ctx.get("модель"), ctx["токены"])
        c = {"токены": ctx["токены"], "время": местное(ctx.get("время")), "модель": ctx.get("модель"),
             "цена_кэш": кэш, "цена_без_кэша": без}
    планы = [{"ключ": k, "роль": x["role"]} for k, x in sorted(сессии_планов.plans_of(rec, known).items(),
                                                                 key=lambda kv: kv[1]["at"], reverse=True)]
    cwd = rec["cwds"][0] if rec.get("cwds") else rec.get("cwd")
    проект = проект_папки(cwd, root)          # вне папки проектов — None, узел «прочее», даже если сессия правила план
    return {"id": sid, "обвязка": "claude", "проект": проект, "cwd": (cwd or "").replace("\\", "/") or None,
            "планы": планы, "заголовок": rec.get("title"), "промт": rec.get("prompt"),
            "начало": местное(rec.get("start")), "конец": местное(rec.get("end")), "ctx": c,
            "вид": rec.get("kind") or "обычная", "состояние": live.get(sid, "закончена")}


def собрать(records, known_files, tasks, live_rows, now: dt.datetime, root: Path, codex_db=None, opencode_db=None):
    """Словарь файла данных. records — {sid: запись scan()}; known_files — {ключ плана: путь файла} всех планов на диске;
    tasks — задачи пульта (статус и next открытых планов); live_rows — живые сессии пульта (sid, bg)."""
    since = now - dt.timedelta(days=ДНЕЙ)
    edge = since.isoformat(timespec="seconds")
    known = set(known_files)
    open_tasks = {x["id"]: x for x in tasks if x.get("st") not in (None, "бэклог") and x["id"] in known}
    # у отвечающей сессии бывают и строки фона других планов: «идёт» сильнее, строки фона — первыми
    live = {s["sid"]: ("фон" if s.get("bg") else "идёт") for s in sorted(live_rows, key=lambda s: not s.get("bg")) if s.get("sid")}
    сессии, ошибки = [], []
    for sid, rec in records.items():
        if not rec.get("start"):
            continue
        s = claude_сессия(sid, rec, known, root, live)
        if (s["конец"] or "") >= edge or any(p["ключ"] in open_tasks for p in s["планы"]) or sid in live:
            сессии.append(s)
    for reader, db in ((сессии_обвязок.codex_sessions, codex_db), (сессии_обвязок.opencode_sessions, opencode_db)):
        if db is None:
            continue
        rows, errs = reader(Path(db), since)
        ошибки += errs
        for s in rows:
            s["проект"], s["планы"] = проект_папки(s.get("cwd"), root), []
            if s.get("ctx") and s["ctx"].get("токены") and "цена_кэш" not in s["ctx"]:
                s["ctx"]["цена_кэш"], s["ctx"]["цена_без_кэша"] = None, None     # цены моделей других семейств не знаем
            сессии.append(s)
    планы = {}
    for k in {p["ключ"] for s in сессии for p in s["планы"]}:
        x = open_tasks.get(k)
        if x:
            планы[k] = {"проект": x["p"], "план": k.split("/", 1)[1], "заголовок": x["t"], "статус": x["st"],
                        "next": x.get("next"), "путь": x.get("file")}
        else:
            f = known_files.get(k)
            t, st = шапка_плана(Path(f)) if f else (None, None)
            планы[k] = {"проект": k.split("/", 1)[0], "план": k.split("/", 1)[1], "заголовок": t or k.split("/", 1)[1],
                        "статус": st or CLOSED, "next": None, "путь": str(f) if f else None}
    сессии.sort(key=lambda s: s.get("конец") or s.get("начало") or "", reverse=True)
    return {"версия": ВЕРСИЯ, "собрано": now.isoformat(timespec="seconds"), "ошибки": ошибки, "планы": планы,
            "сессии": сессии}
