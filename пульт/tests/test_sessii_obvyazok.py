# -*- coding: utf-8 -*-
"""Сессии Codex и OpenCode из sqlite ."""
import json
import sqlite3
from datetime import datetime

import importlib.util
from pathlib import Path

_P = Path(__file__).resolve().parents[1] / "сессии_обвязок.py"
_sp = importlib.util.spec_from_file_location("сессии_обвязок", _P)
O = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(O)
SINCE = datetime(2026, 12, 1)
MS = int(datetime(2026, 12, 9, 10, 0).timestamp() * 1000)
OLD = int(datetime(2026, 11, 1).timestamp() * 1000)


def oc_db(path, sessions, messages=()):
    c = sqlite3.connect(path)
    c.execute("create table session_v2 (id text, parent_id text, directory text, title text, model text, "
              "time_created int, time_updated int, time_busy int, time_idle int, time_archived int)")
    c.execute("create table session_message (id text, session_id text, type text, seq int, time_created int, "
              "time_updated int, data text)")
    c.executemany("insert into session_v2 values (?,?,?,?,?,?,?,?,?,?)", sessions)
    c.executemany("insert into session_message values (?,?,?,?,?,?,?)", messages)
    c.commit()
    c.close()


def msgs(sid):
    u = json.dumps({"text": "О чём проект?" + "я" * 300})
    a1 = json.dumps({"time": {"completed": MS}, "model": {"id": "glm"},
                     "tokens": {"input": 100, "cache": {"read": 50, "write": 5}}})
    a2 = json.dumps({"time": {"completed": MS + 1000}, "model": {"id": "glm"},
                     "tokens": {"input": 8000, "output": 9, "cache": {"read": 27000, "write": 10}}})
    return [("m1", sid, "user", 1, MS, MS, u), ("m2", sid, "assistant", 2, MS, MS, a1),
            ("m3", sid, "assistant", 3, MS, MS, a2)]


def test_opencode_обычная(tmp_path):
    db = tmp_path / "папка с пробелом и кириллицей" / "o.db"
    db.parent.mkdir()
    oc_db(db, [("s1", None, "C:\\P\\Мой Проект", "Суть", "{}", MS, MS, 10, 20, None)], msgs("s1"))
    out, err = O.opencode_sessions(db, SINCE)
    assert err == [] and len(out) == 1
    s = out[0]
    assert (s["id"], s["обвязка"], s["cwd"], s["заголовок"], s["вид"]) == ("s1", "opencode", "C:/P/Мой Проект", "Суть", "обычная")
    assert len(s["промт"]) == 200 and s["промт"].startswith("О чём")
    assert s["ctx"]["токены"] == 8000 + 27000 + 10 and s["ctx"]["модель"] == "glm"
    assert s["состояние"] == "закончена" and "проект" not in s and "планы" not in s
    assert s["начало"].startswith("2026-12-09T10:00")


def test_opencode_подсессия_пропущена_и_since(tmp_path):
    db = tmp_path / "o.db"
    oc_db(db, [("s1", None, "d", "t", "{}", MS, MS, None, None, None),
               ("sub", "s1", "d", "t", "{}", MS, MS, None, None, None),
               ("old", None, "d", "t", "{}", OLD, OLD, None, None, None)])
    out, _ = O.opencode_sessions(db, SINCE)
    assert [s["id"] for s in out] == ["s1"]
    assert out[0]["ctx"] is None and out[0]["промт"] is None and out[0]["состояние"] == "неизвестно"


def test_opencode_busy_больше_idle(tmp_path):
    db = tmp_path / "o.db"
    oc_db(db, [("s1", None, "d", "t", "{}", MS, MS, 30, 20, None)])
    assert O.opencode_sessions(db, SINCE)[0][0]["состояние"] == "идёт"


def test_нет_файла_пусто_с_причиной(tmp_path):
    out, err = O.opencode_sessions(tmp_path / "нет.db", SINCE)
    assert out == [] and len(err) == 1 and err[0].startswith("база OpenCode не найдена")
    out, err = O.codex_sessions(tmp_path / "нет.sqlite", SINCE)
    assert out == [] and len(err) == 1 and err[0].startswith("база Codex не найдена")


def test_чужая_схема(tmp_path):
    db = tmp_path / "x.db"
    c = sqlite3.connect(db)
    c.execute("create table other (a int)")
    c.commit()
    c.close()
    out, err = O.opencode_sessions(db, SINCE)
    assert out == [] and err and err[0].startswith("база OpenCode не прочитана:")
    out, err = O.codex_sessions(db, SINCE)
    assert out == [] and err[0].startswith("база Codex не прочитана:")


def cx_db(path, rows):
    c = sqlite3.connect(path)
    c.execute("create table threads (id text, rollout_path text, created_at int, updated_at int, source text, cwd text, "
              "title text, tokens_used int, archived int, first_user_message text, model text, thread_source text, "
              "created_at_ms int, updated_at_ms int)")
    c.executemany("insert into threads values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()


def test_codex_с_rollout_и_без(tmp_path):
    ro = tmp_path / "r.jsonl"
    ev = lambda i: json.dumps({"type": "event_msg", "timestamp": "2026-12-09T07:00:00Z", "payload": {
        "type": "token_count", "info": {"last_token_usage": {"input_tokens": i, "cached_input_tokens": 5}}}})
    ro.write_text("\n".join([ev(100), json.dumps({"type": "other"}), ev(4321)]), encoding="utf-8")
    db = tmp_path / "c.sqlite"
    cx_db(db, [("a", str(ro), MS // 1000, MS // 1000, "cli", "C:\\P\\x", "T", 1, 0, "привет", "gpt-5", "user", MS, MS),
               ("b", str(tmp_path / "нет.jsonl"), MS // 1000, MS // 1000, "exec", "C:\\P\\x", None, 1, 0, None, "gpt-5", None, MS, MS),
               ("c", None, 1, 1, "cli", "C:\\P\\x", None, 1, 0, None, None, None, OLD, OLD),
               ("d", None, MS // 1000, MS // 1000, "cli", "C:\\P\\x", None, 1, 1, None, None, None, MS, MS)])
    out, err = O.codex_sessions(db, SINCE)
    assert err == [] and [s["id"] for s in out] == ["a", "b"]  # c — старая, d — в архиве
    a, b = out
    assert a["ctx"]["токены"] == 4321 and a["ctx"]["модель"] == "gpt-5" and a["ctx"]["время"]
    assert a["вид"] == "обычная" and a["состояние"] == "неизвестно" and a["cwd"] == "C:/P/x" and a["промт"] == "привет"
    assert b["ctx"] is None and b["вид"] == "служебная" and b["заголовок"] is None
