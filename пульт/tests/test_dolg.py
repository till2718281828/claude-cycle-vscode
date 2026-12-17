# -*- coding: utf-8 -*-
"""Технический долг: разбор пометки, просрочка, индекс, история и ход."""
import datetime as dt

import pytest

from pult_tree import S, backlog, build_compat, plan, task, tree_th


def bl6(*rows):
    """Бэклог с шестой колонкой «Долг»."""
    lines = ["| Задача | Приоритет | Срок | Создана | Примечание | Долг |", "|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "# Бэклог\n\n" + "\n".join(lines) + "\n"


# ── разбор значения ────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw, want", [
    ("в · 2026-12-10 · выпуск ДДС 2026-11", ("в", "2026-12-10", "выпуск ДДС 2026-11")),
    ("с · 2026-11-30", ("с", "2026-11-30", "")),
    ("Н·2027-01-15·Python 3.15", ("н", "2027-01-15", "Python 3.15")),
])
def test_разбор_пометки(raw, want):
    d = S.parse_debt(raw)
    assert (d["price"], d["due"], d["event"]) == want


@pytest.mark.parametrize("raw", ["", "—", "-", None])
def test_пусто_не_долг(raw):
    assert S.parse_debt(raw) is None


@pytest.mark.parametrize("raw", ["долг", "x · 2026-12-10", "в · завтра", "в", "в · 2026-13-40"])
def test_битая_пометка_ошибка(raw):
    with pytest.raises(ValueError):
        S.parse_debt(raw)


# ── просрочка и вес ────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("today, due, overdue", [
    ("2026-11-23", "2026-11-29", True),    # понедельник, дата — воскресенье той же недели
    ("2026-11-29", "2026-11-29", True),    # воскресенье, день в день
    ("2026-11-23", "2026-11-30", False),   # следующий понедельник — ещё нет
    ("2026-11-30", "2026-11-30", True),    # наступила новая неделя
    ("2026-11-23", "2026-11-01", True),    # прошла
])
def test_просрочка_до_конца_недели(today, due, overdue):
    d = S.debt_state(S.parse_debt(f"с · {due}"), dt.date.fromisoformat(today))
    assert d["overdue"] is overdue
    assert d["weight"] == (4 if overdue else 2)


def test_веса_цен():
    today = dt.date(2026, 11, 23)
    assert [S.debt_state(S.parse_debt(f"{p} · 2027-01-01"), today)["weight"] for p in "всн"] == [3, 2, 1]
    assert S.debt_state(S.parse_debt("в · 2026-11-01"), today)["weight"] == 6


# ── разбор таблицы ─────────────────────────────────────────────────────────────────────────────────────────────
def test_экранированная_черта_не_режет_ячейки(tmp_path):
    f = tmp_path / "Бэклог.md"
    f.write_text(bl6(["Регулярка a\\|b", "P3", "", "2026-11-01", "прим", "н · 2027-01-01"]), encoding="utf-8")
    r = S.backlog_rows(f)[0]
    assert r["t"] == "Регулярка a\\|b" and r["note"] == "прим" and r["debt"] == "н · 2027-01-01"


def test_пять_колонок_без_долга(tmp_path):
    f = tmp_path / "Бэклог.md"
    f.write_text(backlog(["Старая", "P2", "", "2026-11-01", "прим"]), encoding="utf-8")
    assert S.backlog_rows(f)[0]["debt"] == ""


# ── сборка ─────────────────────────────────────────────────────────────────────────────────────────────────────
def build_on(tree, today):
    return build_compat(tree.root, dt.date.fromisoformat(today), _th(tree), git=tree.git,
                        commands=tree.root / "нет-общих-команд.json")


def _th(tree, **extra):
    return tree_th(долг={"файл": str(tree.root / "долг-недели.json"), **extra})


def test_долг_у_задач_индекс_и_разбивка(tree):
    tree.project("А")
    tree.project("Б")
    tree.write("А/_Служебное/Бэклог.md", bl6(
        ["Сверка ДДС", "P2", "", "2026-11-01", "", "в · 2026-11-25 · выпуск ДДС"],   # просрочен: 3×2 = 6
        ["Кодировки", "P3", "", "2026-11-01", "", "с · 2027-01-15 · Python 3.15"],     # 2
        ["Идея", "P3", "", "2026-11-01", "", ""]))
    tree.write("Б/_Служебное/Планы/p.md", plan("в работе", title="План с долгом", долг="н · 2026-12-20"))  # 1
    d = build_on(tree, "2026-11-23")

    assert task(d, "Идея")["debt"] is None
    assert task(d, "Сверка ДДС")["debt"]["overdue"] is True
    t = d["debt"]
    assert (t["count"], t["overdue"], t["overdue_high"], t["index"]) == (3, 1, 1, 9)
    assert {p["p"]: (p["count"], p["index"]) for p in t["projects"]} == {"А": (2, 8), "Б": (1, 1)}


def test_битая_пометка_в_ошибках_данных(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["Строка", "P2", "", "2026-11-01", "", "в · когда-нибудь"]))
    d = build_on(tree, "2026-11-23")
    assert [e["kind"] for e in d["errors"]] == ["долг"]
    assert task(d, "Строка")["debt"] is None


def test_долг_в_бэклоге_и_в_плане_считается_один_раз(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["Сверка", "P2", "", "2026-11-01", "", "в · 2026-12-10 · выпуск"]))
    tree.write("А/_Служебное/Планы/p.md", plan("в работе", title="Сверка расчётов ДДС", долг="в · 2026-12-10 · выпуск"))
    d = build_on(tree, "2026-11-23")
    assert (d["debt"]["count"], d["debt"]["index"]) == (1, 3)
    assert task(d, "Сверка")["debt"]["dup"] is True


def test_план_без_поля_не_долг_битое_поле_ошибка(tree):
    tree.project("А")
    tree.write("А/_Служебное/Планы/a.md", plan("в работе", title="Без поля"))
    tree.write("А/_Служебное/Планы/b.md", plan("в работе", title="Битое", долг="нет"))
    d = build_on(tree, "2026-11-23")
    assert task(d, "Без поля")["debt"] is None and task(d, "Битое")["debt"] is None
    assert [e["kind"] for e in d["errors"]] == ["долг"]


def test_один_план_гасит_одну_строку(tree):
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(["Раз", "P2", "", "2026-11-01", "", "с · 2026-12-10"],
                                             ["Два", "P2", "", "2026-11-01", "", "с · 2026-12-10"]))
    tree.write("А/_Служебное/Планы/p.md", plan("в работе", title="План", долг="с · 2026-12-10"))
    d = build_on(tree, "2026-11-23")
    assert (d["debt"]["count"], d["debt"]["index"]) == (2, 4)


def test_просроченный_в_в_нужно_вам_а_с_нет(tree):
    # решение 17: причина внимания только у просроченного долга цены «в»
    tree.project("А")
    tree.write("А/_Служебное/Бэклог.md", bl6(
        ["Высокий", "P3", "", "2026-11-20", "", "в · 2026-11-25 · выпуск ДДС"],
        ["Средний", "P3", "", "2026-11-20", "", "с · 2026-11-25"],
        ["Будущий", "P3", "", "2026-11-20", "", "в · 2027-01-01"]))
    d = build_on(tree, "2026-11-23")
    texts = lambda title: [r["text"] for r in task(d, title)["reasons"]]
    assert texts("Высокий") == ["долг в просрочен · выпуск ДДС"]
    assert texts("Средний") == [] and texts("Будущий") == []
    assert d["counts"]["attention"] == 1
