# -*- coding: utf-8 -*-
"""Счётчик «Нужно вам» — только действия пользователя; предупреждения отдельно."""
from pult_tree import S, backlog, plan

PLANS = "_Служебное/Планы"


def _tree(tree):
    tree.project("П")
    tree.write(f"П/{PLANS}/a.md", plan("ждёт вас", ("x", " "), title="Решить", ждёт="СТОП 1: решение"))     # now / decide
    tree.write(f"П/{PLANS}/b.md", plan("в работе", ("x", " "), title="Запустить"))                          # now / start
    tree.write(f"П/{PLANS}/c.md", plan("в работе", ("x", " "), title="Внешнее", ждёт="внешнее — ответ СТО"))  # external
    tree.write(f"П/{PLANS}/d.md", plan("в работе", ("x", " "), title="Скоро срок", срок="2026-10-20"))      # now / start + warn
    tree.write(f"П/{PLANS}/e.md", plan("черновик", (" ",), title="Черновик"))                                # parked + wait
    tree.write("П/_Служебное/Бэклог.md", backlog(["Строка со сроком", "P2", "2026-10-19", "2026-10-01", ""]))  # warn, не в полосе
    tree.write("П/_Служебное/сигналы.json", '[{"текст": "сбой", "уровень": "warn", "дата": "2026-10-16"}]')
    return tree.build()


def test_attention_равно_строкам_нужно_вам(tree):
    d = _tree(tree)
    now = [x for x in d["tasks"] if x.get("lane") == "now"]
    pipes = [p for p in d["pipelines"] if p.get("lane") == "now"]
    crit = [s for P in d["projects"] for s in P["sig"] if s["уровень"] == "crit"]
    assert d["counts"]["attention"] == len(now) + len(pipes) + len(crit) == 3
    assert {x["t"] for x in now} == {"Решить", "Запустить", "Скоро срок"}


def test_предупреждения_отдельно(tree):
    d = _tree(tree)
    # вне полосы «Нужно вам», но с причиной внимания: внешнее (wait), черновик (wait), строка бэклога (warn), сигнал warn
    assert d["counts"]["warnings"] == 4


def test_список_хуков_совпадает_со_счётчиком(tree):
    d = _tree(tree)
    att = S.attention(d)
    assert len(att) == d["counts"]["attention"]
    assert {r["задача"] for r in att} == {"Решить", "Запустить", "Скоро срок"}
    assert all(r["причины"] for r in att)


def test_критичный_сигнал_в_списке_и_счётчике(tree):
    tree.project("П")
    tree.write("П/_Служебное/сигналы.json", '[{"текст": "выгрузка упала", "уровень": "crit", "дата": "2026-10-16"}]')
    d = tree.build()
    att = S.attention(d)
    assert d["counts"]["attention"] == len(att) == 1 and att[0]["задача"] == "выгрузка упала"
