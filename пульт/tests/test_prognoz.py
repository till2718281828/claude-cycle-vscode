# -*- coding: utf-8 -*-
"""Прогноз плана и очередь ваших действий.

История эталонов — 20 фактов 1…20 мин: по правилу ближайшего ранга P50 = 10-е значение = 10, P85 = 17-е = 17.
"""
import datetime as dt
import json

import pytest

from pult_tree import S, plan, task, tree_th

P = S.прогноз
NOW = dt.datetime(2026, 10, 16, 12, 0)      # сборка за тестовый день считает «сейчас» полднем
PLANS = "_Служебное/Планы"
NIGHT = [23, 8]


def doc(*lines, status="в работе", title="План", **fm):
    head = "\n".join([f"статус: {status}"] + [f"{k}: {v}" for k, v in fm.items()])
    return f"---\n{head}\n---\n\n# {title}\n\n## Шаги\n" + "\n".join(lines) + "\n\n## Отклонения\n"


def past(n=20, mark="⏱ {} мин", who=""):
    """Закрытый план с n фактами 1…n мин."""
    return doc(*[f"- [x] **Шаг {i}. Шаг** — {who} критерий. {mark.format(i)}" for i in range(1, n + 1)], status="закрыт")


def build(tree, text, history=None, name="2026-10-10-p.md", **th):
    tree.project("П")
    tree.write(f"П/{PLANS}/{name}", text)
    if history:
        tree.write(f"П/{PLANS}/2026-01-01-old.md", history)
    data = tree.build(**th)
    return data, next(t for t in data["tasks"] if t["st"] != "бэклог")


def live(tree, name="2026-10-10-p", minutes=0, folder="П"):
    """Живая сессия, которая правит план: файл начала и журнал."""
    starts, logs = tree.root / "старты", tree.root / "журналы"
    since = NOW - dt.timedelta(minutes=minutes)
    (logs / "п").mkdir(parents=True, exist_ok=True)
    starts.mkdir(exist_ok=True)
    (starts / f"старт-{name}.txt").write_text(f"{since.isoformat()}\n{tree.root / folder}", encoding="utf-8")
    row = {"type": "assistant", "timestamp": "2026-10-16T08:00:00Z", "uuid": "1", "cwd": str(tree.root / folder), "message": {
        "content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": str(tree.root / folder / PLANS / f"{name}.md")}}]}}
    (logs / "п" / f"{name}.jsonl").write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
    return {"живые": {"старты": str(starts), "журналы": str(logs), "часов": 2}}


# ── разбор шага ─────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("mark, estimate, fact, planned", [
    ("⏱ ~25 мин", 25, None, None),
    ("⏱ 22 мин (прогноз 10, оценка 25)", None, 22, 10),
    ("⏱ 38 мин (прогноз ~16)", None, 38, 16),
    ("⏱ 7 мин (прогноз не объявлен)", None, 7, None),
    ("⏱ ~25 мин ⏱ 22 мин (прогноз 10, оценка 25)", 25, 22, 10),
    ("разбор `⏱ ~5 мин` и «⏱ 9 мин»", None, None, None),        # пример пометки в тексте шага
    ("", None, None, None),
])
def test_разбор_пометки(mark, estimate, fact, planned):
    s = P.steps(f"## Шаги\n- [x] **Шаг 1. Шаг** — критерий. {mark}\n")[0]
    assert (s["estimate"], s["fact"], s["planned"], s["bad"]) == (estimate, fact, planned, False)


@pytest.mark.parametrize("mark", ["⏱ ~два часа", "⏱ ~N мин", "⏱ ~0 мин", "⏱ ~1 ч", "⏱ 25 мин", "⏱ скоро"])
def test_битая_оценка_в_ошибки_данных(tree, mark):
    data, x = build(tree, doc(f"- [ ] **Шаг 1. Шаг** — критерий. {mark}"), past())
    assert [e["kind"] for e in data["errors"]] == ["оценка"]
    assert x["forecast"]["minutes_p50"] == 10               # битая оценка — как без оценки


@pytest.mark.parametrize("field, want", [
    ("", ["шаг 2"]),                                        # поля нет — предыдущий шаг
    ("Блокирован: —.", []),
    ("Блокирован: шаг 1.", ["шаг 1"]),
    ("Блокирован: шаг 1, СТОП 1. ⏱ ~5 мин", ["шаг 1", "СТОП 1"]),
    ("Блокирован: шаги 1–2.", ["шаг 1", "шаг 2"]),
    ("Блокирован: шаги 1, 2; выгрузка 03.11.", ["шаг 1", "шаг 2"]),
    ("Блокирован: СТОП.", ["СТОП 1"]),                      # без номера — ближайший выше
    ("Блокирован: СТОП по таблице операций.", ["СТОП 1"]),
    ("Блокирован: шаг 6а.", ["шаг 6а"]),
    ("Блокирован: /verify.", []),
    ("Блокирован: — (в любой момент).", []),
    ("Блокирован: нет.", []),
    ("Блокирован: 6а.", ["шаг 6а"]),
    ("Блокирован: шаг 2 (после 1 декабря).", ["шаг 2"]),
    ("Блокирован: шаг 1, СТОП 1 (9577c8e).", ["шаг 1", "СТОП 1"]),
    ("Блокирован: план «Другой» закрыт.", ["шаг 2"]),       # неясно — зависимый
])
def test_блокировки(field, want):
    text = ("## Шаги\n- [x] **Шаг 6а. А** — к.\n- [x] **Шаг 1. А** — к.\n- [ ] **СТОП 1: показ**\n- [ ] **Шаг 2. Б** — к.\n"
            f"- [ ] **Шаг 3. В** — критерий.\n  {field}\n")
    assert P.steps(text)[-1]["deps"] == want


@pytest.mark.parametrize("field, want", [
    ("", "основная сессия"), ("Исполнитель: основная сессия.", "основная сессия"),
    ("Исполнитель: субагент `general-purpose`, модель `opus` — сверка.", "субагент opus"),
    ("Исполнитель: sonnet.", "субагент sonnet"), ("Исполнитель: субагент.", "субагент"),
    ("Исполнитель: workflow (ultracode), ~6 агентов.", "workflow"),
    # рубеж 2: группа «GLM» отложена до 20 шагов — шаг GLM считается по основной сессии, разбор не падает
    ("Исполнитель: GLM — механическая правка.", "основная сессия"),
])
def test_исполнитель(field, want):
    assert P.steps(f"## Шаги\n- [ ] **Шаг 1. Шаг** — {field}\n")[0]["who"] == want


# ── P50 и P85 ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_без_оценки_по_фактам_исполнителя(tree):
    _, x = build(tree, doc("- [ ] **Шаг 1. Шаг** — критерий."), past())
    assert (x["forecast"]["minutes_p50"], x["forecast"]["minutes_p85"], x["forecast"]["basis"]) == (10, 17, 20)


def test_с_оценкой_по_разбросу_факт_к_прогнозу(tree):
    # прогноз 10, факты 1…20: отношения 0,1…2,0, P50 = 1,0, P85 = 1,7; оценка 30 → 30 и 51
    _, x = build(tree, doc("- [ ] **Шаг 1. Шаг** — критерий. ⏱ ~30 мин"), past(mark="⏱ {} мин (прогноз 10, оценка 25)"))
    assert (x["forecast"]["minutes_p50"], x["forecast"]["minutes_p85"]) == (30, 51)


def test_сумма_двух_шагов_логнормальная():
    # s = ln 1,7 / 1,0364 = 0,5120; среднее 11,40, дисперсия 38,96; сумма 22,80 и 77,91 → медиана 21,26, P85 31,32
    assert P.total([(10, 17), (10, 17)]) == (pytest.approx(21.26, abs=0.01), pytest.approx(31.32, abs=0.01))
    assert P.total([(10, 17)]) == (pytest.approx(10), pytest.approx(17))
    assert P.total([(5, 5), (7, 7)]) == (pytest.approx(12), pytest.approx(12))


def test_мало_данных_по_типу_исполнителя(tree):
    # у основной сессии 20 фактов, у workflow — 9: числа нет, хотя история плана длинная
    text = doc("- [ ] **Шаг 1. Шаг** — Исполнитель: workflow (ultracode), ~6 агентов.")
    tree.project("П")
    tree.write(f"П/{PLANS}/2026-01-02-old.md", past(9, who="Исполнитель: workflow."))
    _, x = build(tree, text, past())
    f = x["forecast"]
    assert (f["why"], f["minutes_p50"], f["eta_p50"]) == ("мало данных: workflow (9)", None, None)


def test_субагент_без_своей_модели_по_всем_субагентам():
    h = P.history([{"who": "субагент opus", "fact": 8, "planned": None, "done": True, "stop": False}] * 10)
    v, n = P.samples({"who": "субагент haiku", "estimate": None}, h)
    assert (v, n) == ([8] * 10, 10)


def test_остаток_идущего_шага():
    v = list(range(1, 21))
    assert P.remaining(v, 0) == (10, 17)
    assert P.remaining(v, 8) == (6, 11)                 # остались 9…20, 12 наблюдений: P50 — 6-е, 14; P85 — 11-е, 19
    assert P.remaining(v, 11) is None                   # длиннее — девять наблюдений, «мало данных»


# ── точка, где вы нужны ────────────────────────────────────────────────────────────────────────────────────────
THREE = ["- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к. Блокирован: —.", "- [ ] **СТОП 1: показ** Блокирован: шаг 2.",
         "- [ ] **Шаг 3. В** — к. Блокирован: СТОП 1."]


def test_стоп_в_середине(tree):
    _, x = build(tree, doc(*THREE), past(), **live(tree))
    f = x["forecast"]
    assert f["need"] == {"at": "2026-10-16 12:10", "p85": "2026-10-16 12:17", "text": "СТОП 1: показ"}
    assert [(i["key"], i["state"]) for i in f["items"]] == [("шаг 2", "run"), ("СТОП 1", "me"), ("шаг 3", "after")]
    assert f["eta_p50"] > f["need"]["at"] and f["eta_p85"] > f["eta_p50"]
    assert (x["lane"], x["lane_why"]) == ("soon", "понадобитесь ≈12:10: СТОП 1: показ")


def test_без_стопа_точка_в_конце(tree):
    _, x = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(), **live(tree))
    f = x["forecast"]
    assert f["need"] == {"at": f["eta_p50"], "p85": f["eta_p85"], "text": "проверка"}
    assert (f["eta_p50"], f["eta_p85"]) == ("2026-10-16 12:10", "2026-10-16 12:17")


def test_скоро_по_порогу(tree):
    _, x = build(tree, doc(*THREE), past(), **live(tree), скоро_понадобитесь_часов=0.1)
    assert x["lane"] == "running"


def test_независимый_шаг_идёт_пока_стоп_ждёт(tree):
    lines = THREE[1:] + ["- [ ] **Шаг 4. Г** — к. Блокирован: шаг 2."]
    _, x = build(tree, doc(*lines), past(), **live(tree))
    by = {i["key"]: i for i in x["forecast"]["items"]}
    assert by["шаг 4"]["state"] == "auto" and by["шаг 4"]["a"] == by["шаг 2"]["b"]         # не ждёт ответа на СТОП


def test_идёт_дольше_обычного(tree):
    _, x = build(tree, doc(*THREE), past(), **live(tree, minutes=40))
    assert x["forecast"]["step"] == {"key": "шаг 2", "elapsed": 40, "p50": 10, "over": True}
    f = x["forecast"]
    assert (f["why"], f["need"], f["eta_p50"]) == ("мало данных: шаг 2 идёт дольше обычного", None, None)
    assert [(i["key"], i["state"]) for i in f["items"]] == [("шаг 2", "unknown"), ("СТОП 1", "unknown"), ("шаг 3", "unknown")]
    assert (x["lane"], f["stops"], f["steps"]) == ("running", 1, 2)


def test_простаивающий_план_не_на_шкале(tree):
    data, x = build(tree, doc(*THREE), past())
    f = x["forecast"]
    assert (x["lane"], x["lane_group"], f["on_scale"], f["eta_p50"], f["need"]) == ("now", "start", False, None, None)
    assert (f["minutes_p50"], f["minutes_p85"], f["steps"], data["queue"]) == (21, 31, 2, [])


def test_ждёт_стоп_сейчас(tree):
    data, x = build(tree, doc(*THREE, ждёт="СТОП 1: показ макета"), past())
    assert x["forecast"]["need"]["at"] == "2026-10-16 12:00"
    assert [q["name"] for q in data["queue"]] == ["СТОП 1: показ макета"]
    # сессии нет: агент начнёт после вашего ответа
    assert all(i["state"] == "after" for i in x["forecast"]["items"] if i["key"].startswith("шаг"))


@pytest.mark.parametrize("wait, held", [("результаты запросов из Desktop", "шаг 2"), ("шаг 3: решение — какой вариант", "шаг 3")])
def test_решение_вне_стопов(tree, wait, held):
    data, x = build(tree, doc(*THREE[:2], "- [ ] **Шаг 3. В** — к. Блокирован: —.", ждёт=wait), past())
    by = {i["key"]: i for i in x["forecast"]["items"]}
    assert data["queue"][0]["name"] == wait and by[held]["a"] >= by["вы"]["b"]


def test_к_проверке_минута_в_очереди(tree):
    data, x = build(tree, plan("в работе", ("x", "x")), past())
    assert [(q["name"], q["p50"]) for q in data["queue"]] == [("запустить /cycle:verify", 1)]
    assert x["forecast"]["end"] == "проверка"


def test_наружу_кончается_допуском(tree):
    _, x = build(tree, doc(*THREE, наружу="да — отчёт"), past(), **live(tree))
    assert x["forecast"]["items"][-1]["name"] == "допуск к выдаче" and x["forecast"]["end"] == "выдача"


def test_стоп_допуск_второй_раз_не_добавляется(tree):
    stop = "- [ ] **СТОП 1: допуск пользователя** Блокирован: шаг 1."
    _, x = build(tree, doc("- [x] **Шаг 1. А** — к.", stop, наружу="да", ждёт="СТОП 1 — прочитать отчёт"), past())
    assert [i["name"] for i in x["forecast"]["items"]] == ["СТОП 1 — прочитать отчёт"]


def test_внешнее_и_отложенное_без_прогноза(tree):
    for text in (doc(*THREE, status="ждёт вас", ждёт="внешнее — ответ"), doc(*THREE, status="отложен"), doc(*THREE, status="черновик")):
        assert build(tree, text, past())[1]["forecast"] is None


def test_шаг_без_истории_посреди_цепочки(tree):
    lines = ["- [ ] **Шаг 1. А** — Исполнитель: workflow (ultracode). Блокирован: —.", "- [ ] **Шаг 2. Б** — к. Блокирован: —.",
             "- [ ] **СТОП 1: показ** Блокирован: шаг 2.", "- [ ] **СТОП 2: ещё** Блокирован: шаг 1."]
    _, x = build(tree, doc(*lines), past(), **live(tree))
    f = x["forecast"]
    assert f["step"]["key"] == "шаг 1" and f["why"] == "мало данных: workflow (0)"
    assert {i["key"]: i["state"] for i in f["items"]} == {k: "unknown" for k in ("шаг 1", "шаг 2", "СТОП 1", "СТОП 2")}
    assert (f["stops"], f["on_scale"], x["lane"]) == (2, False, "running")


def test_план_без_галочек_без_числа(tree):
    data, x = build(tree, "---\nстатус: в работе\nждёт: правка методики\nнаружу: да\n---\n\n# П\n\n## Шаги\n1. Первое\n2. Второе\n", past())
    f = x["forecast"]
    assert (f["why"], f["eta_p50"], f["minutes_p50"]) == ("мало данных: в плане нет шагов с галочками", None, None)
    assert [q["name"] for q in data["queue"]] == ["правка методики"]        # допуск — после работы, её длительность неизвестна


def test_пустая_строка_внутри_шага():
    text = "## Шаги\n- [x] **Шаг 1. А** — к.\n\n- [ ] **Шаг 2. Б** — к.\n\n  Критерий: есть.\n  Блокирован: —. ⏱ ~7 мин\n\nТекст.\n  Блокирован: шаг 1.\n"
    s = P.steps(text)[-1]
    assert (s["deps"], s["estimate"]) == ([], 7)


def test_вложенные_шаги_заменяют_родителя(tree):
    lines = ["- [x] **Шаг 8. А** — к.", "- [ ] **Шаг 9. Заход** — Исполнитель: sonnet. Блокирован: шаг 8.", "  - [x] **9.1 Разбор** — к.",
             "  - [ ] **СТОП: обновить pbip**", "  - [ ] **9.7 Записка** — к.", "- [ ] **Шаг 10. Итог** — к. Блокирован: шаг 9."]
    by = {s["key"]: s for s in P.steps("## Шаги\n" + "\n".join(lines))}
    assert (by["шаг 9.1"]["deps"], by["СТОП"]["deps"], by["шаг 9.7"]["deps"]) == (["шаг 8"], ["шаг 9.1", "шаг 8"], ["СТОП", "шаг 8"])
    _, x = build(tree, doc(*lines, ждёт="СТОП 9.6 — открыть pbip"), past())
    items = x["forecast"]["items"]
    assert [(i["key"], i["name"]) for i in items] == [("СТОП", "СТОП 9.6 — открыть pbip"), ("шаг 9.7", "9.7 Записка"), ("шаг 10", "Шаг 10. Итог")]


@pytest.mark.parametrize("wait, names", [
    ("СТОПы 1 и 2", ["СТОП 1: показ", "СТОП 2: ещё"]),
    ("СТОП 1, 2", ["СТОП 1: показ", "СТОП 2: ещё"]),
    ("СТОП: показ макета", ["СТОП: показ макета"]),
    ("решение по шагу 3 — какой вариант", ["решение по шагу 3 — какой вариант"]),
    ("СТОП 2: ещё раз", ["СТОП 2: ещё раз"]),
])
def test_что_ждут_сейчас(tree, wait, names):
    lines = ["- [ ] **Шаг 1. А** — к. Блокирован: —.", "- [ ] **СТОП 1: показ** Блокирован: шаг 1.", "- [ ] **СТОП 2: ещё** Блокирован: шаг 1.",
             "- [ ] **Шаг 3. В** — к. Блокирован: шаг 1."]
    data, x = build(tree, doc(*lines, ждёт=wait), past())
    now = "2026-10-16 12:00"
    assert sorted(q["name"] for q in data["queue"] if q["ready"] == now) == names
    assert x["forecast"]["need"]["text"] in names


def test_к_проверке_наружу_кончается_допуском(tree):
    data, x = build(tree, plan("в работе", ("x", "x"), наружу="да"), past())
    assert [q["name"] for q in data["queue"]] == ["запустить /cycle:verify", "допуск к выдаче"]
    assert x["forecast"]["end"] == "выдача"


def test_круговая_зависимость_не_вешает(tree):
    _, x = build(tree, doc("- [ ] **Шаг 1. А** — к. Блокирован: шаг 2.", "- [ ] **Шаг 2. Б** — к. Блокирован: шаг 1."), past(), **live(tree))
    assert len(x["forecast"]["items"]) == 2


# ── очередь ────────────────────────────────────────────────────────────────────────────────────────────────────
def row(me, *agent, live=False, active=""):
    items = [P.item("вы", "действие", "me", me, me)]
    items += [P.item(f"шаг {i}", "ш", "ag", m, m, ["вы"]) for i, m in enumerate(agent)]
    return {"items": items, "live": live, "active": active}


def test_очередь_без_наложений_сверху_вниз_по_шкале():
    # шагов на минуту больше у нижних — порядок всё равно по строкам: выше та, где активность позже
    rows = [row(10, 5, active="2026-10-16 11:00"), row(10, 5, 5, 5, active="2026-10-15"), row(2, 5, active="2026-10-14 09:00")]
    q = P.schedule(rows, NOW, NIGHT)
    assert [rows.index(r) for r, _ in q] == [0, 1, 2]
    assert [(x["a"], x["b"]) for _, x in q] == [(NOW + dt.timedelta(minutes=a), NOW + dt.timedelta(minutes=b)) for a, b in ((0, 10), (10, 20), (20, 22))]


def test_верхнее_не_готово_нижнее_готовое_сейчас():
    top = {"items": [P.item("шаг 1", "ш", "ag", 60, 60), P.item("вы", "СТОП", "me", 5, 5, ["шаг 1"])], "live": True, "active": "2026-10-16 12:00"}
    q = P.schedule([top, row(10, active="2026-10-15")], NOW, NIGHT)
    assert [(x["ready"], x["a"]) for _, x in q] == [(NOW, NOW), (NOW + dt.timedelta(minutes=60),) * 2]


def test_вечером_строго_по_строкам():
    late = NOW.replace(hour=22, minute=50)
    q = P.schedule([row(20, 5, active="2026-10-16 22:00"), row(5, *[5] * 20, active="2026-10-10")], late, NIGHT)
    morning = NOW.replace(day=17, hour=8)
    assert [(x["p50"], x["a"]) for _, x in q] == [(20, morning), (5, morning + dt.timedelta(minutes=20))]


def test_равная_активность_сначала_названное_в_ждёт():
    a, b = row(10, active="2026-10-16"), row(10, active="2026-10-16")
    b["items"][0]["asked"] = True
    q = P.schedule([a, b], NOW, NIGHT)
    assert [r is b for r, _ in q] == [True, False]


@pytest.mark.parametrize("now, start", [("22:30", "2026-10-16 22:30"), ("22:55", "2026-10-17 08:00"), ("23:30", "2026-10-17 08:00"),
                                         ("03:00", "2026-10-16 08:00"), ("08:00", "2026-10-16 08:00")])
def test_ночь_вашу_работу_не_занимает(now, start):
    at = dt.datetime.combine(NOW.date(), dt.time.fromisoformat(now))
    assert P.awake(at, 10, NIGHT).strftime("%Y-%m-%d %H:%M") == start


def test_действие_длиннее_дня_не_вешает():
    assert P.awake(NOW.replace(hour=8), 1000, NIGHT) == NOW.replace(hour=8)
    assert P.awake(NOW, 1000, NIGHT) == NOW.replace(day=17, hour=8)


# ── ваше время на СТОПе ────────────────────────────────────────────────────────────────────────────────────────
def test_время_на_стопе_по_виду_или_общее():
    common = [(m, "решение") for m in range(1, 10)] + [(30, "чтение")]
    assert P.my_minutes(common, "чтение", 10) == (5, 9, 10)                     # вида меньше десяти — общие числа
    assert P.my_minutes(common + [(40, "чтение")] * 9, "чтение", 10) == (40, 40, 10)
    assert P.my_minutes(common[:9], "чтение", 10) == (10, 10, 0)                # истории нет — минуты вида из порогов


def test_эпизод_стопа_в_журнале(tmp_path):
    f, rows = tmp_path / "s.jsonl", []

    def add(minute, typ, content):
        rows.append({"type": typ, "uuid": str(len(rows)), "timestamp": f"2026-10-16T{8 + minute // 60:02}:{minute % 60:02}:00Z", "message": {"content": content}})

    def tick(minute, old, new):
        add(minute, "assistant", [{"type": "tool_use", "name": "Edit", "input": {
            "file_path": str(tmp_path / "П" / PLANS / "p.md"), "old_string": old, "new_string": new}}])
    add(0, "user", "начинай")
    add(5, "assistant", "готово")
    tick(6, "- [ ] **Шаг 1", "- [x] **Шаг 1")
    add(10, "user", "поправь")                  # 4 мин
    add(11, "assistant", "поправил")
    add(60, "user", "ок")                       # 49 мин — пауза, не работа
    tick(61, "- [ ] **СТОП 1: показ", "- [x] **СТОП 1: показ** сделан")
    tick(62, "- [ ] **СТОП 2: ещё", "- [x] **СТОП 2: ещё")      # без ваших реплик — не эпизод
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    assert S.сессии_планов.scan(f, tmp_path)["stops"] == [[4.0, "СТОП 1: показ** сделан"]]


@pytest.mark.parametrize("content, meta, want", [
    ("ок", None, True), ([{"type": "image"}], None, True), ("\n<pasted_content id=\"1\">\nвывод</pasted_content>", None, True),
    ("<command-name>/cycle:execute</command-name>", None, True), ('<channel source="telegram">ок</channel>', True, True),
    ([{"type": "tool_result", "content": "x"}], None, False), ("<task-notification>", None, False),
    ("<system-reminder>", None, False), ("Another Claude session sent a message", None, False), ("служебное", True, False),
])
def test_реплика_пользователя(content, meta, want):
    assert S.сессии_планов.is_reply({"message": {"content": content}, "isMeta": meta}) is want


def test_активные_минуты_идущего_шага(tmp_path):
    f = tmp_path / "s.jsonl"

    def rows(*items):
        f.write_text("\n".join(json.dumps({"type": "assistant", "uuid": str(i), "timestamp": f"2026-10-16T08:{m:02}:00Z", "message": {
            "content": [{"type": "tool_use", "name": n, "input": inp}]}}, ensure_ascii=False) for i, (m, n, inp) in enumerate(items)), encoding="utf-8")
        return S.сессии_планов.scan(f, tmp_path)["step_minutes"]
    look = ("Bash", {"command": "ls"})
    assert rows((0, *look), (5, "Skill", {"skill": "cycle:execute"}), (12, *look)) == 7
    assert rows((0, *look), (5, "Bash", {"command": 'git commit -m "p: шаг 1 — готово"'}), (9, *look), (40, *look)) == 4      # 31 мин — пауза


def test_в_данных_нет_внутренних_полей(tree):
    data, x = build(tree, doc(*THREE, ждёт="СТОП 1"), past())
    assert "plan_steps" not in x
    json.dumps(data, ensure_ascii=False)
