# -*- coding: utf-8 -*-
"""Данные панели «Сессии» — сессии-данные.json."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

from pult_tree import S

Z = S.сессии_планов
П = S.сессии_панели
ROOT = Path("/Projects").resolve()          # корень проектов в путях этой ОС: C:\Projects или /Projects
OUT = str(Path("/Другое").resolve())        # папка вне корня проектов
NOW = dt.datetime(2026, 12, 9, 12, 0)
FILES = {"П/2026-12-01-a": ROOT / "П/_Служебное/Планы/2026-12-01-a.md",
         "П/2026-12-02-b": ROOT / "П/_Служебное/Планы/2026-12-02-b.md",
         "Q/2026-10-01-old": ROOT / "Q/_Служебное/Планы/2026-10-01-old.md",
         "Q/2026-10-02-closed": ROOT / "Q/_Служебное/Планы/2026-10-02-closed.md"}
TASKS = [{"id": "П/2026-12-01-a", "p": "П", "t": "План А", "st": "в работе", "next": None, "file": "a.md"},
         {"id": "П/2026-12-02-b", "p": "П", "t": "План Б", "st": "в работе", "next": "verify", "file": "b.md"},
         {"id": "Q/2026-10-01-old", "p": "Q", "t": "Старый открытый", "st": "отложен", "next": None, "file": "o.md"}]


def rec(tmp_path, sid, day, plan=None, cwd=str(ROOT / "П"), title=None):
    """Запись указателя по маленькому журналу: правка плана plan (путь под ROOT) в день day."""
    rows = [{"type": "user", "message": {"content": "Начни"}}]
    if title:
        rows.insert(0, {"type": "ai-title", "aiTitle": title})
    if plan:
        rows.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit",
                                                                   "input": {"file_path": str(FILES[plan])}}]}})
    rows.append({"type": "assistant", "message": {"model": "claude-opus-5-5", "content": [],
                 "usage": {"input_tokens": 10, "cache_read_input_tokens": 120_000, "cache_creation_input_tokens": 0}}})
    f = tmp_path / f"{sid}.jsonl"
    f.write_text("\n".join(json.dumps({"uuid": f"{sid}{i}", "timestamp": f"{day}T08:{i:02d}:00.000Z", "cwd": cwd, **r},
                                      ensure_ascii=False) for i, r in enumerate(rows)) + "\n", encoding="utf-8")
    return Z.scan(f, str(ROOT))


def build(tmp_path, records, live=(), **kw):
    return П.собрать(records, FILES, TASKS, list(live), NOW, ROOT, **kw)


def test_окно_и_открытые_планы(tmp_path):
    r = {"a1": rec(tmp_path, "a1", "2026-12-08", "П/2026-12-01-a", title="Первая"),
         "a2": rec(tmp_path, "a2", "2026-12-07", "П/2026-12-01-a"),
         "b1": rec(tmp_path, "b1", "2026-12-05", "П/2026-12-02-b"),
         "free": rec(tmp_path, "free", "2026-12-06"),
         "old-open": rec(tmp_path, "old-open", "2026-09-01", "Q/2026-10-01-old", cwd=str(ROOT / "Q")),
         "old-closed": rec(tmp_path, "old-closed", "2026-09-01", "Q/2026-10-02-closed", cwd=str(ROOT / "Q")),
         "fresh-closed": rec(tmp_path, "fresh-closed", "2026-12-01", "Q/2026-10-02-closed", cwd=str(ROOT / "Q")),
         "outside": rec(tmp_path, "outside", "2026-12-04", cwd=OUT),
         "outside-plan": rec(tmp_path, "outside-plan", "2026-12-04", "П/2026-12-01-a", cwd=OUT)}
    # у отвечающей a1 есть и строка фона другого плана — она всё равно «идёт»
    d = build(tmp_path, r, live=[{"sid": "a1"}, {"sid": "b1", "bg": {"desc": "x"}}, {"sid": "a1", "bg": {"desc": "y"}}])
    by = {s["id"]: s for s in d["сессии"]}
    assert set(by) == {"a1", "a2", "b1", "free", "old-open", "fresh-closed", "outside", "outside-plan"}      # старая закрытого — нет
    assert [s["id"] for s in d["сессии"]][:2] == ["a1", "a2"]                                 # новые сверху
    assert by["a1"]["планы"] == [{"ключ": "П/2026-12-01-a", "роль": "план"}] and by["a1"]["заголовок"] == "Первая"
    assert (by["a1"]["состояние"], by["b1"]["состояние"], by["a2"]["состояние"]) == ("идёт", "фон", "закончена")
    assert by["free"]["планы"] == [] and by["free"]["проект"] == "П" and by["outside"]["проект"] is None
    assert by["outside-plan"]["проект"] is None and by["outside-plan"]["планы"][0]["ключ"] == "П/2026-12-01-a"   # вне папки проектов — «прочее»
    assert by["a1"]["ctx"]["токены"] == 120_010 and by["a1"]["ctx"]["модель"] == "claude-opus-5-5"
    assert by["a1"]["ctx"]["цена_кэш"] is None and by["a1"]["ctx"]["цена_без_кэша"] is None   # цен моделей нет
    assert d["планы"]["П/2026-12-02-b"]["next"] == "verify" and d["планы"]["П/2026-12-01-a"]["заголовок"] == "План А"
    assert d["планы"]["Q/2026-10-02-closed"]["статус"] == "закрыт"        # нет на диске — закрытым по ключу
    assert d["версия"] == 1 and d["ошибки"] == []


def test_codex_и_opencode_и_ошибки(tmp_path):
    oc = tmp_path / "oc.db"
    c = sqlite3.connect(oc)
    c.execute("create table session_v2 (id text)")                   # чужая схема — ошибка, не падение
    c.commit()
    c.close()
    d = build(tmp_path, {}, codex_db=tmp_path / "нет.sqlite", opencode_db=oc)
    assert d["сессии"] == [] and len(d["ошибки"]) == 2
    assert d["ошибки"][0].startswith("база Codex не найдена") and d["ошибки"][1].startswith("база OpenCode не прочитана")


def test_сбой_панели_не_валит_пульт(tree, monkeypatch):
    """Сбой сборки данных панели не мешает пульту: данные пульта собраны, ошибка — в errors пульта."""
    def boom(*a, **k):
        raise RuntimeError("сломано")
    monkeypatch.setattr(S.сессии_панели, "собрать", boom)
    data = tree.build()
    assert data["_сессии_панели"] is None and data["tasks"] is not None
    assert any("панель сессий" in str(e) for e in data["errors"])


def test_панель_в_дереве_без_журналов(tree):
    d = tree.build()["_сессии_панели"]
    assert d["версия"] == 1 and d["сессии"] == [] and d["ошибки"] == []


def test_базы_обвязок_по_настройке_и_по_умолчанию(tmp_path, monkeypatch):
    """Настройка — как задана (относительный путь — от папки проектов); без неё — место по умолчанию; у демо — нет."""
    root = tmp_path / "проекты"
    th = {"панель_сессий": {"codex": "демо/codex.sqlite", "opencode": str(tmp_path / "oc.db")}}
    assert S.session_dbs(th, root) == (root / "демо/codex.sqlite", tmp_path / "oc.db")
    monkeypatch.setattr(S, "default_session_dbs", lambda: {"codex": tmp_path / "c.sqlite"})
    assert S.session_dbs({"панель_сессий": {"codex": "", "opencode": ""}}, root) == (tmp_path / "c.sqlite", None)
    assert S.session_dbs({}, root, demo=True) == (None, None)


def test_места_по_умолчанию(tmp_path, monkeypatch):
    """Codex — state_<N>.sqlite с наибольшим N в $CODEX_HOME; OpenCode — opencode/opencode.db в $XDG_DATA_HOME."""
    import pult_tree
    fresh = pult_tree._load()                     # без подмены из conftest
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "cx"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert fresh.default_session_dbs() == {}
    for n in ("state_4.sqlite", "state_12.sqlite", "state_5.sqlite"):
        (tmp_path / "cx").mkdir(exist_ok=True)
        (tmp_path / "cx" / n).write_bytes(b"")
    (tmp_path / "xdg" / "opencode").mkdir(parents=True)
    (tmp_path / "xdg" / "opencode" / "opencode.db").write_bytes(b"")
    assert fresh.default_session_dbs() == {"codex": tmp_path / "cx" / "state_12.sqlite",
                                           "opencode": tmp_path / "xdg" / "opencode" / "opencode.db"}


def test_запись_файла_панели(tree, tmp_path):
    """write кладёт данные панели отдельным файлом и не тащит их в пульт-данные.json."""
    data = tree.build()
    out = tmp_path / "out"
    S.write(out, data)
    panel = json.loads((out / "сессии-данные.json").read_text(encoding="utf-8"))
    assert panel["версия"] == 1
    assert "_сессии_панели" not in json.loads((out / "пульт-данные.json").read_text(encoding="utf-8"))
    assert "_сессии_панели" in data                # данные сборки write не портит
