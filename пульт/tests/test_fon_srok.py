# -*- coding: utf-8 -*-
"""Срок фоновой команды по истории её прогонов."""
import datetime as dt

import pytest

from pult_tree import S
import сессии_планов as SP
from stranitsa import needs_browser, page
from test_fon import bash_bg, bg_session, note, stop, utc, write_log
from test_prognoz import NOW, THREE, build, doc, past

TWO = ("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к.")


# ── скрипт и аргументы ────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("command, want", [
    ('mkdir -p x && ../.venv/Scripts/python.exe -X utf8 обновить.py б а > "$TEMP/x.log" 2>&1', ("обновить.py", "'а' 'б'")),
    ('python обновить.py а б 2>&1 | tail -5', ("обновить.py", "'а' 'б'")),           # тот же набор — тот же ключ
    ('pwsh -NoProfile -File "C:/A B/glm.ps1" -Review -Plan p.md', ("glm.ps1", "-Plan -Review p.md")),
    ("python обновить.py --dry-run X", ("обновить.py", "--dry-run X")),                # ключ после скрипта — аргумент
    ('python обновить.py "A B"', ("обновить.py", "'A B'")),                           # кавычки держат границу слова
    ("python обновить.py A B", ("обновить.py", "A B")),
    ("C:\\Home\\x\\python.exe C:\\P\\Данные\\обновить.py A", ("обновить.py", "A")),
    ("grep -rn foo --include=*.py .", (None, "")),
    ("python -m pytest -q", (None, "")),
    ("python долго.py; echo готово", ("долго.py", "")),
    ('python x.py "незакрытая', (None, "")),
    ("python отклонения.py 1664 > лог.txt", ("отклонения.py", "1664")),                # число перед «>» через пробел — аргумент
    ("python отклонения.py 1664 2>&1 | grep x", ("отклонения.py", "1664")),
    ("python a.py X\necho done", ("a.py", "X")),                                      # следующая строка — другая команда
    ("python a.py X \\\n  --flag Y", ("a.py", "--flag X Y")),                         # перенос «\» — та же команда
])
def test_скрипт_и_аргументы(command, want):
    assert SP.script_of(command) == want


def test_прогоны_только_завершённые_уведомлением(tmp_path):
    f = tmp_path / "s.jsonl"
    write_log(f, [*bash_bg("t1", "b1", "раз", utc(100)), note("b1", utc(40)),
                  *bash_bg("t2", "b2", "снятая", utc(30)), *stop("t3", "b2", utc(20)),
                  *bash_bg("t4", "b4", "идёт", utc(10))])
    assert SP.bg_runs(f) == [{"script": "долго.py", "args": "", "minutes": 60.0}]


# ── срок ──────────────────────────────────────────────────────────────────────────────────────────────────────
def runs(*pairs):
    return [{"script": "обновить.py", "args": a, "minutes": m} for a, m in pairs]


def bg(minutes_ago, args="t7"):
    return {"script": "обновить.py", "args": args, "since": f"{NOW - dt.timedelta(minutes=minutes_ago):%Y-%m-%d %H:%M}"}


def test_срок_по_тем_же_аргументам():
    h = runs(("t7", 200), ("t7", 240), ("t7", 260), ("a", 10), ("b", 15))
    e = S.bg_estimate(bg(60), h, NOW)
    assert (e["n"], e["basis"], e["over"], e["elapsed"]) == (3, "по 3 прогонам обновить.py", False, 60)
    assert e["p50"] == 180.0                      # остаток по прогонам длиннее прошедшего: 140, 180, 200


def test_мало_тех_же_аргументов_берутся_все_прогоны_скрипта():
    e = S.bg_estimate(bg(5), runs(("t7", 240), ("a", 10), ("b", 20)), NOW)
    assert e["n"] == 3 and e["basis"].endswith("(любые аргументы)") and e["p50"] == 15.0


def test_мало_прогонов_срок_по_истории_шагов():
    assert S.bg_estimate(bg(5), runs(("t7", 240), ("a", 10)), NOW) is None
    assert S.bg_estimate({**bg(5), "script": None}, runs(("t7", 240),) * 3, NOW) is None


def test_дольше_всех_прогонов():
    e = S.bg_estimate(bg(300), runs(("t7", 200), ("t7", 240), ("t7", 250)), NOW)
    assert e["over"] and e["max"] == 250 and "p50" not in e


# ── пульт ─────────────────────────────────────────────────────────────────────────────────────────────────────
def with_history(tree, minutes_ago, run_minutes=(60, 60, 60)):
    """Сессия ждёт `python долго.py`; ещё три сессии — завершённые прогоны того же скрипта по run_minutes мин."""
    th = bg_session(tree, minutes_ago)
    logs = tree.root / "журналы" / "п"
    for k, m in enumerate(run_minutes):
        write_log(logs / f"h{k}.jsonl", [*bash_bg(f"t{k}", f"h{k}", "раньше", utc(2000 + m)), note(f"h{k}", utc(2000))])
    th["сессии_планов"] = {"журналы": str(tree.root / "журналы"), "файл": str(tree.root / "указатель.json")}
    return th


def test_срок_фона_от_запуска_по_прогонам(tree):
    data, x = build(tree, doc(*TWO), past(), **with_history(tree, 30), скоро_понадобитесь_часов=0.1)
    f, est = x["forecast"], x["bg"]["est"]
    assert est["basis"] == "по 3 прогонам долго.py" and not est["over"]
    first = f["items"][0]
    assert first["state"] == "bg" and (first["a"], first["b"]) == (f"{NOW:%Y-%m-%d %H:%M}", f"{NOW + dt.timedelta(minutes=30):%Y-%m-%d %H:%M}")
    assert f["step"]["p50"] == 60 and f["step"]["elapsed"] == 30      # «обычно 60» — по прогонам, не по истории шагов (10)


def test_фон_дольше_всех_прогонов_открытый_отрезок_и_тревога(tree):
    data, x = build(tree, doc(*THREE), past(), **with_history(tree, 90))
    f = x["forecast"]
    assert x["bg"]["est"]["over"] and f["on_scale"]
    assert f["why"] == "фон идёт 1 ч 30 мин, дольше всех прогонов (макс. 60 мин)"
    assert [(i["key"], i["state"], i.get("open"), i["b"]) for i in f["items"]] == \
        [("шаг 2", "bg", True, None), ("СТОП 1", "unknown", None, None), ("шаг 3", "unknown", None, None)]
    assert x["lane_why"].startswith("⚠ фон дольше обычного — проверьте, не завис ли: обновить Данные")
    assert {"kind": "warn", "text": "фон дольше обычного — проверьте, не завис ли"} in x["reasons"]


@needs_browser
def test_открытый_отрезок_до_края_окна(tree, tmp_path):
    data, x = build(tree, doc(*THREE), past(), **with_history(tree, 90))
    tl = page(data, tmp_path).section("Когда понадобитесь")
    row = next(r for r in tl.all("tl-r") if r.attrs.get("data-id") == x["id"])
    segs = row.all("tl-s")
    assert len(segs) == 1 and "bg" in segs[0].cls
    assert "конец неизвестен" in segs[0].attrs["title"] and "дольше всех прогонов (макс. 60 мин)" in segs[0].attrs["title"]
    assert "left: 0%" in segs[0].attrs["style"] and "100%" in segs[0].attrs["style"]       # от «сейчас» (12:00) до края окна


@needs_browser
def test_тревога_в_строке_плана_и_данные_без_срока(tree, tmp_path):
    """Строка плана в «Агент работает» показывает тревогу, а не «шаг идёт N мин»; данные прежнего сборщика (bg без est)
    рисуются с подписью «срок по истории шагов»."""
    data, x = build(tree, doc(*TWO), past(), **with_history(tree, 90))
    (tmp_path / "a").mkdir()
    lane = page(data, tmp_path / "a").section("Агент работает")
    row = next(r for r in lane.all("row") if x["t"] in r.text)
    assert "⚠ фон дольше обычного — проверьте, не завис ли" in row.text and "идёт 90 мин" not in row.text
    data, x = build(tree, doc(*TWO), past(), **with_history(tree, 30), скоро_понадобитесь_часов=0.1)
    for t in data["tasks"]:
        if t.get("bg"):
            t["bg"].pop("est")
    (tmp_path / "b").mkdir()
    tl = page(data, tmp_path / "b").section("Когда понадобитесь")
    seg = next(r for r in tl.all("tl-r") if r.attrs.get("data-id") == x["id"]).all("tl-s")[0]
    assert "bg" in seg.cls and "срок по истории шагов" in seg.attrs["title"]
