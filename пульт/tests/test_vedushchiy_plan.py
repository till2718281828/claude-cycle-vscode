# -*- coding: utf-8 -*-
"""Ведущий план проекта («Сейчас» и фаза): план с живой сессией обходит стоп другого плана, стоп остаётся счётчиком.

Случай: в проекте шла сессия по одному плану (к проверке), а строка проекта показывала другой, старый план
на СТОПе.
"""
from pult_tree import S


def task(id_, st, step=(1, 2), next_=None, live=None, pr="P1"):
    return {"id": id_, "st": st, "step": list(step), "next": next_, "live": live, "pr": pr}


def lead(*tasks):
    P = {"prof": "B", "cycle": True, "path": "C:\\P\\П"}
    S.lead_and_stage(P, list(tasks), None)
    return P


def test_живой_план_обходит_стоп():
    stop = task("П/zatraty", "ждёт вас", (18, 18), next_="wait")
    live = task("П/trudnye", "в работе", (8, 8), next_="verify", live="уверенно")
    P = lead(stop, live)
    assert P["now"] == {"kind": "ready", "text": "к проверке", "task": "П/trudnye"}
    assert P["phase"] == {"i": 2, "stop": False, "text": "проверка", "task": "П/trudnye", "also_stop": 1}


def test_без_живой_сессии_стоп_ведущий():
    stop = task("П/zatraty", "ждёт вас", (18, 18), next_="wait")
    other = task("П/trudnye", "в работе", (8, 8), next_="verify", live="вероятно")
    P = lead(other, stop)
    assert P["now"]["task"] == "П/zatraty" and P["now"]["kind"] == "stop"
    assert P["phase"]["stop"] and P["phase"]["text"] == "исполнение 18/18 · СТОП" and P["phase"]["also_stop"] == 0


def test_живой_план_сам_на_стопе_и_допуск_в_счётчике():
    live_stop = task("П/a", "ждёт вас", live="уверенно")
    admit = task("П/b", "ждёт вас", next_="admit")
    P = lead(admit, live_stop)
    assert P["now"]["task"] == "П/a" and P["phase"]["stop"] and P["phase"]["also_stop"] == 1
