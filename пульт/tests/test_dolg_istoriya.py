# -*- coding: utf-8 -*-
"""Технический долг: недельная история, +a/−b, цвет."""
import datetime as dt
import json
import os
import subprocess
import sys

import pytest

from pult_tree import S, build_compat, plan, tree_th


def bl6(*rows):
    lines = ["| Задача | Приоритет | Срок | Создана | Примечание | Долг |", "|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "# Бэклог\n\n" + "\n".join(lines) + "\n"


def week(monday, index, overdue=0, items=()):
    """Запись истории: items — (проект, задача, цена, дата)."""
    return {"неделя": monday, "индекс": index, "долгов": len(items), "просрочено": overdue,
            "долги": [{"p": p, "t": t, "price": c, "due": d} for p, t, c, d in items]}


def hist(tree, *weeks):
    f = tree.root / "долг-недели.json"
    f.write_text(json.dumps({"недели": list(weeks)}, ensure_ascii=False), encoding="utf-8")
    return f


def build(tree, today="2026-11-25"):
    th = tree_th(долг={"файл": str(tree.root / "долг-недели.json"), "недель": 12})
    return build_compat(tree.root, dt.date.fromisoformat(today), th, git=tree.git, commands=tree.root / "нет.json")


# ── снимок ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_пустая_история_ход_только_текущая_неделя(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["Долг", "P2", "", "2026-11-01", "", "с · 2027-01-01"]))
    t = build(tree)["debt"]
    assert [w["week"] for w in t["weeks"]] == ["2026-11-23"]
    assert (t["added"], t["gone"], t["arrow"], t["level"]) == (0, 0, "", "ok")


def test_снимок_перезаписывает_текущую_неделю_и_добавляет_новую(tree):
    f = tree.root / "долг-недели.json"
    S.save_debt_week(f, week("2026-11-16", 5))
    S.save_debt_week(f, week("2026-11-23", 7))
    S.save_debt_week(f, week("2026-11-23", 9))
    assert [(w["неделя"], w["индекс"]) for w in json.loads(f.read_text(encoding="utf-8"))["недели"]] == \
        [("2026-11-16", 5), ("2026-11-23", 9)]


def test_снимок_держит_последние_недели(tree):
    f = tree.root / "долг-недели.json"
    monday = dt.date(2026, 1, 5)
    for i in range(60):
        S.save_debt_week(f, week((monday + dt.timedelta(weeks=i)).isoformat(), i))
    assert len(json.loads(f.read_text(encoding="utf-8"))["недели"]) == 52


def test_битая_история_ошибка_данных_но_сборка_идёт(tree):
    tree.write("долг-недели.json", "{битый")
    d = build(tree)
    assert "долг" in [e["kind"] for e in d["errors"]] and d["debt"]["weeks"]


# ── +a/−b ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_новый_и_погашенный(tree):
    tree.project("А")
    hist(tree, week("2026-11-16", 3, items=[("А", "Старый", "в", "2027-01-01")]))
    tree.write("А/_Служебное/Бэклог.md", bl6(["Новый", "P2", "", "2026-11-20", "", "с · 2027-02-01"]))
    t = build(tree)["debt"]
    assert (t["added"], t["gone"]) == (1, 1)


def test_переезд_в_план_с_другим_названием_не_погашение(tree):
    tree.project("А")
    hist(tree, week("2026-11-16", 3, items=[("А", "Сверка ДДС", "в", "2026-12-10")]))
    tree.write("А/_Служебное/Планы/p.md", plan("в работе", title="Сверка расчётов ДДС против журнала",
                                               долг="в · 2026-12-10 · выпуск"))
    t = build(tree)["debt"]
    assert (t["added"], t["gone"]) == (0, 0)


def test_прошлая_неделя_берётся_последняя_до_текущей(tree):
    tree.project("А")
    hist(tree, week("2026-11-02", 0), week("2026-11-09", 2, items=[("А", "X", "н", "2027-01-01")]),
         week("2026-11-23", 99))
    tree.write("А/_Служебное/Бэклог.md", bl6(["X", "P2", "", "2026-11-01", "", "н · 2027-01-01"]))
    t = build(tree)["debt"]
    assert (t["added"], t["gone"], t["arrow"]) == (0, 0, "↓")
    assert [w["week"] for w in t["weeks"]] == ["2026-11-02", "2026-11-09", "2026-11-23"]
    assert t["weeks"][-1]["index"] == 1


# ── цвет ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_красный_просрочен_долг_цены_в(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["X", "P2", "", "2026-11-01", "", "в · 2026-11-28"]))
    assert build(tree)["debt"]["level"] == "crit"


def test_жёлтый_просрочен_не_в(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["X", "P2", "", "2026-11-01", "", "с · 2026-11-28"]))
    assert build(tree)["debt"]["level"] == "warn"


@pytest.mark.parametrize("prev, level", [((1, 1), "ok"), ((2, 1), "ok"), ((1, 2), "warn"), ((0, 0), "warn")])
def test_зелёный_если_индекс_не_рос_две_недели(tree, prev, level):
    # сейчас индекс 1 (один долг «н» без просрочки); prev — индексы двух прошлых недель, старшая первой
    tree.project("А")
    hist(tree, week("2026-11-09", prev[0]), week("2026-11-16", prev[1]))
    tree.write("А/_Служебное/Бэклог.md", bl6(["X", "P2", "", "2026-11-01", "", "н · 2027-01-01"]))
    assert build(tree)["debt"]["level"] == level


# ── запись из запуска ──────────────────────────────────────────────────────────────────────────────────────────
def run_main(tree, tmp_path, *args):
    """Запуск собрать.py: состояние монитора — в папке --out; журналы и VS Code — пустые папки теста, не настоящие."""
    cfg = tmp_path / "настройки.json"
    cfg.write_text(json.dumps({"журналы": str(tmp_path / "нет-журналов"), "vscode_storage": str(tmp_path / "нет-vscode")},
                              ensure_ascii=False), encoding="utf-8")
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path / "нет-claude")}
    return subprocess.run([sys.executable, str(S.HERE / "собрать.py"), "--root", str(tree.root), "--config", str(cfg),
                           "--out", str(tmp_path / "st"), "--quiet", *args], capture_output=True, text=True, env=env)


def test_запуск_с_today_историю_не_пишет(tree, tmp_path):
    r = run_main(tree, tmp_path, "--today", "2026-11-25")
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "st" / "долг-недели.json").exists()


def test_путь_истории_в_папке_состояния(tmp_path):
    assert S.debt_history_file(tmp_path) == tmp_path / "долг-недели.json"
    assert S.debt_history_file(None) is None


def test_сбой_записи_не_роняет(tmp_path, capsys):
    S.save_debt_week_safe(tmp_path / "нет" / "\0плохо.json", week("2026-11-23", 1), quiet=False)
    assert "долг" in capsys.readouterr().err


def test_запуск_на_сегодня_пишет_историю(tree, tmp_path):
    r = run_main(tree, tmp_path)
    assert r.returncode == 0, r.stderr
    weeks = json.loads((tmp_path / "st" / "долг-недели.json").read_text(encoding="utf-8"))["недели"]
    assert len(weeks) == 1 and "snapshot" not in (tmp_path / "st" / "пульт-данные.json").read_text(encoding="utf-8")


def test_битая_история_не_перезаписывается(tmp_path, capsys):
    f = tmp_path / "долг-недели.json"
    f.write_text("{битый", encoding="utf-8")
    S.save_debt_week_safe(f, week("2026-11-23", 1))
    assert f.read_text(encoding="utf-8") == "{битый" and "долг" in capsys.readouterr().err


def test_негодная_запись_истории_ошибка_данных_без_падения(tree):
    hist(tree, week("2026-11-16", 3), {"неделя": "2026-11-09", "долги": [{"p": "А"}]})
    d = build(tree)
    assert "долг" in [e["kind"] for e in d["errors"]]
    assert [w["week"] for w in d["debt"]["weeks"]] == ["2026-11-16", "2026-11-23"]


def test_история_с_негодной_записью_не_перезаписывается_и_не_роняет(tmp_path, capsys):
    f = tmp_path / "долг-недели.json"
    text = json.dumps({"недели": [{"индекс": 5}]}, ensure_ascii=False)
    f.write_text(text, encoding="utf-8")
    S.save_debt_week_safe(f, week("2026-11-23", 1))
    assert f.read_text(encoding="utf-8") == text and "негодные" in capsys.readouterr().err
