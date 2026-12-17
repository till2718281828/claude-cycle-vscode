# -*- coding: utf-8 -*-
"""Сессии Codex и OpenCode из их sqlite-баз для панели «Сессии».

Формат записи — пульт/сессии-данные-формат.md. Поля «проект» и «планы» заполняет сессии_панели.py.
Базы открываются только на чтение; нет файла — обвязка не установлена (пусто, без ошибки).
"""
import json
import sqlite3
import urllib.parse
from datetime import datetime
from pathlib import Path

PROMPT_LEN = 200
# Codex: source/thread_source этих видов — не интерактивный запуск (exec, субагент, ревью, mcp-сервер)
_СЛУЖЕБНЫЕ_CODEX = ("exec", "subagent", "sub_agent", "review", "compact", "mcp", "memory")


def _ro(path: Path):
    uri = "file:" + urllib.parse.quote(path.as_posix(), safe="/:") + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=2)


def _iso(ms):
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds")


def _cwd(s):
    return s.replace("\\", "/") if s else None


def _prompt(s):
    s = (s or "").strip()
    return s[:PROMPT_LEN] if s else None


def _since_ms(since: datetime) -> float:
    return since.timestamp() * 1000


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def _json(s):
    try:
        v = json.loads(s) if isinstance(s, str) else None
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


# ── Codex ────────────────────────────────────────────────────────────────────────────────────────────────────
def _codex_ctx(rollout, fallback_ms):
    """Последнее token_count в rollout-файле → {токены, время, модель-заполняет вызывающий} или None."""
    if not rollout:
        return None
    p = Path(rollout)
    if not p.is_file():
        return None
    last = None
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"token_count"' not in line:
                    continue
                j = _json(line)
                pl = (j or {}).get("payload") or {}
                if (j or {}).get("type") == "event_msg" and pl.get("type") == "token_count":
                    u = ((pl.get("info") or {}).get("last_token_usage") or {})
                    if "input_tokens" in u:
                        last = (u["input_tokens"], j.get("timestamp"))
    except OSError:
        return None
    if last is None:
        return None
    t = None
    if last[1]:
        try:
            t = datetime.fromisoformat(str(last[1]).replace("Z", "+00:00")).astimezone().replace(tzinfo=None) \
                .isoformat(timespec="seconds")
        except ValueError:
            t = None
    return {"токены": last[0], "время": t or _iso(fallback_ms)}


def _codex_vid(source, thread_source):
    for v in (source, thread_source):
        s = str(v or "").lower()
        if any(m in s for m in _СЛУЖЕБНЫЕ_CODEX):
            return "служебная"
    return "обычная"


def codex_sessions(db: Path, since: datetime):
    db = Path(db)
    if not db.is_file():
        return [], [f"база Codex не найдена: {db}"]     # путь задан настройкой — молчать нельзя
    try:
        con = _ro(db)
        try:
            con.row_factory = sqlite3.Row
            rows = con.execute("select * from threads").fetchall()
        finally:
            con.close()
        out = []
        lim = _since_ms(since)
        for r in rows:
            k = r.keys()
            upd = r["updated_at_ms"] if "updated_at_ms" in k and r["updated_at_ms"] else (r["updated_at"] or 0) * 1000
            if upd < lim or (r["archived"] if "archived" in k else 0):
                continue
            cre = r["created_at_ms"] if "created_at_ms" in k and r["created_at_ms"] else (r["created_at"] or 0) * 1000
            ctx = _codex_ctx(r["rollout_path"], upd)
            if ctx:
                ctx["модель"] = r["model"] if "model" in k else None
            out.append({
                "id": r["id"], "обвязка": "codex", "cwd": _cwd(r["cwd"]),
                "заголовок": (r["title"] or None) if "title" in k else None,
                "промт": _prompt(r["first_user_message"] if "first_user_message" in k else None),
                "начало": _iso(cre), "конец": _iso(upd), "ctx": ctx,
                "вид": _codex_vid(r["source"] if "source" in k else None,
                                  r["thread_source"] if "thread_source" in k else None),
                "состояние": "неизвестно",
            })
        return out, []
    except Exception as e:  # noqa: BLE001 — база занята, другая схема: не падение, а строка для панели
        return [], [f"база Codex не прочитана: {e}"]


# ── OpenCode ─────────────────────────────────────────────────────────────────────────────────────────────────
def _oc_ctx(con, sid):
    """Токены последнего ответа модели: input + cache.read + cache.write."""
    row = con.execute(
        "select data, time_created from session_message where session_id=? and type='assistant' "
        "order by seq desc, time_created desc limit 12", (sid,)).fetchall()
    for data, tc in row:
        j = _json(data)
        t = (j or {}).get("tokens")
        if not isinstance(t, dict):
            continue
        c = t.get("cache") if isinstance(t.get("cache"), dict) else {}
        total = _num(t.get("input")) + _num(c.get("read")) + _num(c.get("write"))
        if total <= 0:
            continue
        done = ((j.get("time") or {}).get("completed")) or tc
        m = j.get("model")
        return {"токены": int(total), "время": _iso(done), "модель": m.get("id") if isinstance(m, dict) else None}
    return None


def _oc_state(busy, idle):
    if busy is None and idle is None:
        return "неизвестно"
    return "идёт" if (busy or 0) > (idle or 0) else "закончена"


def opencode_sessions(db: Path, since: datetime):
    db = Path(db)
    if not db.is_file():
        return [], [f"база OpenCode не найдена: {db}"]
    try:
        con = _ro(db)
        try:
            rows = con.execute(
                "select id, directory, title, time_created, time_updated, time_busy, time_idle "
                "from session_v2 where parent_id is null and time_archived is null and time_updated >= ?",
                (_since_ms(since),)).fetchall()
            out = []
            for sid, dr, title, tc, tu, busy, idle in rows:
                first = con.execute(
                    "select data from session_message where session_id=? and type='user' order by seq limit 1",
                    (sid,)).fetchone()
                text = (_json(first[0]) or {}).get("text") if first else None
                end = max(x for x in (tu, busy, idle) if x is not None)
                out.append({
                    "id": sid, "обвязка": "opencode", "cwd": _cwd(dr), "заголовок": title or None,
                    "промт": _prompt(text if isinstance(text, str) else None),
                    "начало": _iso(tc), "конец": _iso(end), "ctx": _oc_ctx(con, sid),
                    # надёжного признака запуска не из интерактива в схеме нет
                    "вид": "обычная", "состояние": _oc_state(busy, idle),
                })
        finally:
            con.close()
        return out, []
    except Exception as e:  # noqa: BLE001
        return [], [f"база OpenCode не прочитана: {e}"]
