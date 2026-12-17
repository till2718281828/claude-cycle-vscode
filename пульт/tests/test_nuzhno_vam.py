# -*- coding: utf-8 -*-
"""Действия «Нужно вам» в сборщике монитора: действие, минуты, разблокирует, порядок; поле next готового плана.
Сегодня в дереве — 2026-10-16."""
from pult_tree import S, backlog, plan


def test_нужно_вам_действия_минуты_и_порядок(tree):
    tree.project("P")
    pd = "P/_Служебное/Планы/"
    tree.write(pd + "most.md", plan("ждёт вас", ("x",) * 10 + (" ",), title="Мост", ждёт="владелец отправляет письмо Борису"))
    tree.write(pd + "gotovo.md", plan("в работе", ("x",) * 4, title="Готово"))
    tree.write(pd + "nabrosok.md", plan("черновик", (" ",) * 7, title="Набросок"))
    tree.write(pd + "vitrina.md", plan("ждёт вас", ("x", " ", " "), title="Витрина", ждёт="открыть pbip в Power BI Desktop, обновить"))
    tree.write(pd + "stop.md", plan("ждёт вас", ("x", " ", " ", " "), title="Без ждёт").replace(
        "- [ ] **Шаг 2. Шаг** — критерий.", "- [ ] **СТОП: показать заказчику итоги**"))
    tree.write(pd + "golyj.md", plan("ждёт вас", ("x", " "), title="Голый"))
    tree.write(pd + "data.md", plan("ждёт вас", ("x", " "), title="Замер", ждёт="замер A/B ~14.11 (шаг 8)"))
    tree.write(pd + "prosrochen.md", plan("в работе", ("x", " ", " "), title="Просрочен", срок="2026-10-01"))
    tree.write(pd + "idet.md", plan("в работе", ("x", " "), title="Идёт"))
    tree.write("P/_Служебное/Бэклог.md", backlog(("Bitrix", "P1", "2026-10-01", "2026-09-20", ""),
                                                 ("Мелочь", "P2", "2026-10-01", "2026-09-20", "")))

    d = tree.build()

    by = {x["t"]: x for x in d["tasks"]}
    assert (by["Мост"]["action"], by["Мост"]["atype"], by["Мост"]["minutes"], by["Мост"]["unblock"], by["Мост"]["score"]) == \
        ("владелец отправляет письмо Борису", "отправить", 5, 1, 0.2)
    assert (by["Готово"]["action"], by["Готово"]["minutes"], by["Готово"]["unblock"], by["Готово"]["score"]) == \
        ("запустить /cycle:verify", 1, 1, 1.0)
    assert (by["Набросок"]["action"], by["Набросок"]["atype"], by["Набросок"]["unblock"], by["Набросок"]["score"]) == \
        ("утвердить план", "решение", 7, 1.4)
    assert {"kind": "wait", "text": "черновик: утвердить план"} in by["Набросок"]["reasons"]
    assert (by["Витрина"]["atype"], by["Витрина"]["minutes"], by["Витрина"]["unblock"], by["Витрина"]["score"]) == \
        ("открыть программу", 2, 2, 1.0)
    assert by["Без ждёт"]["action"] == "решение: СТОП: показать заказчику итоги" and by["Без ждёт"]["atype"] == "чтение"
    assert by["Голый"]["action"] == "решение по СТОП" and by["Голый"]["minutes"] == 5
    assert by["Замер"]["action"] is None                       # ждёт даты, не пользователя
    assert by["Просрочен"]["action"] is None and S.has(by["Просрочен"], "crit")   # просроченный план — без действия
    assert (by["Bitrix"]["action"], by["Bitrix"]["unblock"], by["Bitrix"]["score"]) == ("решить: делать или отложить", 1, 0.2)
    assert by["Мелочь"]["action"] is None                      # просрочен, но не P1
    assert by["Идёт"]["action"] is None and by["Идёт"]["score"] is None
    att = S.attention(d)
    # по score; при равенстве — порядок причин (просрочка, ждёт, готово), затем приоритет и срок, затем порядок
    # чтения (планы по имени файла, бэклог после планов); без действия — в конце
    # список — полоса «Нужно вам сейчас»: черновик («На стопе») и замер к дате («Ждёт
    # внешнего») — вне её, план «в работе» без сессии («запустить») — в ней
    assert [r["задача"] for r in att] == ["Витрина", "Готово", "Без ждёт", "Bitrix", "Голый", "Мост",
                                          "Просрочен", "Мелочь", "Идёт"]
    assert att[-1]["причины"] == ["запустить — «продолжай»"]
    assert d["counts"]["wait"] == 6 and d["counts"]["attention"] == 9   # wait — пять «ждёт вас» и черновик
    assert d["counts"]["warnings"] == 2                                  # черновик и замер



def test_тип_действия_по_словам():
    assert S.action_type("регистрация у провайдеров, ключи через ключ.ps1") == "регистрация"
    assert S.action_type("push ветки и проверка экономистами") == "отправить"
    assert S.action_type("СТОП — показ страниц 2–5, правки") == "чтение"
    assert S.action_type("решение по отчётам ревизии") == "чтение"      # цена решения — прочитать отчёты
    assert S.action_type("выбрать вариант") == "решение"
    assert S.action_type("«ок» на комплект") == "ок"
    assert S.action_type("подключить проект к циклу") == "решение"        # «ключ» внутри слова — не регистрация
    assert S.action_type("сообщение боту с чужого аккаунта") == "решение"  # «аккаунт» — не регистрация


def test_срок_в_ждёт_не_убирает_действие(tree):
    """«до 14.11» и «надо … 05.11» — срок действия пользователя, а не ожидание даты."""
    tree.project("P")
    pd = "P/_Служебное/Планы/"
    tree.write(pd + "a.md", plan("ждёт вас", ("x", " "), title="До", ждёт="прочитать отчёт до 14.11"))
    tree.write(pd + "b.md", plan("ждёт вас", ("x", " "), title="Надо", ждёт="надо отправить письмо, срок 05.11"))
    tree.write(pd + "c.md", plan("ждёт вас", ("x", " "), title="Замер", ждёт="замер A/B ~14.11"))
    by = {x["t"]: x for x in tree.build()["tasks"]}
    assert by["До"]["action"] == "прочитать отчёт до 14.11" and by["Надо"]["atype"] == "отправить"
    assert by["Замер"]["action"] is None


def test_допуск_к_выдаче_показывается_а_не_проверка(tree):
    tree.project("P")
    tree.write("P/_Служебное/Планы/a.md", plan("ждёт вас", ("x", "x"), title="Выдача", ждёт="допуск к выдаче"))
    t = {x["t"]: x for x in tree.build()["tasks"]}["Выдача"]
    assert t["action"] == "допуск к выдаче" and [r for r in t["reasons"] if r["kind"] == "wait" and r["text"].endswith(": допуск к выдаче")]
    assert not [r for r in t["reasons"] if r["kind"] == "ready"]


# ── что дальше с готовым планом: поле next ──────────────────────────────────────────────────────────────────
VERIFIED = "\n## Отклонения\n- 2026-10-15, /cycle:verify (ревьюер-кода): блокирующих нет.\n"


def one_plan(tree, text):
    tree.project("P")
    tree.write("P/_Служебное/Планы/a.md", text)
    d = tree.build()
    return d["tasks"][0], d["projects"][0], d["counts"]


def kinds(t, kind):
    return [r["text"] for r in t["reasons"] if r["kind"] == kind]


def test_next_verify(tree):
    t, p, c = one_plan(tree, plan("в работе", ("x", "x")))
    assert t["next"] == "verify" and kinds(t, "ready") == ["шаги выполнены — /cycle:verify"]
    assert t["action"] == "запустить /cycle:verify" and p["now"]["text"] == "к проверке" and p["phase"]["i"] == 2
    assert (c["ready"], c["wait"]) == (1, 0)


def test_next_close_у_проверенного(tree):
    t, p, c = one_plan(tree, plan("в работе", ("x", "x")) + VERIFIED)
    assert t["next"] == "close" and kinds(t, "ready") == ["проверено — /cycle:close-task"]
    assert t["action"] == "закрыть: /cycle:close-task" and t["atype"] == "ок"
    assert p["now"]["text"] == "к закрытию" and p["phase"]["i"] == 3
    assert (c["ready"], c["wait"]) == (1, 0)


def test_next_admit_и_с_неотмеченным_шагом(tree):
    t, p, c = one_plan(tree, plan("ждёт вас", ("x", " "), ждёт="допуск к выдаче — записка") + VERIFIED)
    assert t["next"] == "admit" and not kinds(t, "ready") and kinds(t, "wait")
    assert t["action"] == "допуск к выдаче — записка"
    assert p["now"] == {"kind": "admit", "text": "допуск", "task": t["id"]} and p["phase"]["i"] == 3
    assert (c["ready"], c["wait"]) == (0, 1)


def test_next_wait_при_всех_отмеченных(tree):
    t, p, c = one_plan(tree, plan("ждёт вас", ("x", "x"), ждёт="перевыгрузка витрины") + VERIFIED)
    assert t["next"] == "wait" and not kinds(t, "ready") and kinds(t, "wait")
    assert t["action"] == "перевыгрузка витрины" and p["now"]["text"] == "стоп"
    assert (c["ready"], c["wait"]) == (0, 1)


def test_next_нет_у_плана_в_работе_без_ждёт(tree):
    t, p, c = one_plan(tree, plan("в работе", ("x", " ")))
    assert t["next"] is None and not kinds(t, "wait") and t["action"] is None
    assert c["wait"] == 0 and p["now"]["kind"] == "exec" and not p["phase"]["stop"]


# ── «в работе» с непустым `ждёт:` — как «ждёт вас» ───────────────────────────────────────────────────────────
TWO_STOPS = "СТОП 1: ключ GLM; СТОП 2: регламент согласован"


def test_в_работе_с_ждёт_как_ждёт_вас(tree):
    """Причина, действие и счётчик — те же, что у «ждёт вас»; полоса фаз и «Сейчас» — исполнение, не СТОП."""
    t, p, c = one_plan(tree, plan("в работе", ("x", " ", " "), ждёт=TWO_STOPS))
    assert t["next"] == "wait"
    assert [r for r in kinds(t, "wait") if r.endswith(": " + TWO_STOPS) and r.startswith("ждёт вас ")]
    assert t["action"] == TWO_STOPS and t["atype"] == S.action_type(TWO_STOPS) and t["unblock"] == 2
    assert c["wait"] == 1 and c["ready"] == 0
    assert p["now"]["kind"] == "exec" and p["phase"]["i"] == 1 and not p["phase"]["stop"]
    assert "СТОП" not in p["phase"]["text"]


def test_ждёт_вас_с_прочерком_как_без_текста(tree):
    """«ждёт: —» — пустое: причина без «: —», действие — по СТОПу шагов, как у «ждёт вас» без `ждёт:`."""
    t, _, _ = one_plan(tree, plan("ждёт вас", ("x", " "), ждёт="—"))
    assert t["wait"] is None and t["next"] is None
    assert kinds(t, "wait") and not [r for r in kinds(t, "wait") if "—" in r]
    assert t["action"] == "решение по СТОП"


def test_в_работе_и_ждёт_вас_одинаковы_в_нужно_вам(tree):
    """Три входа решения по тестам: «в работе» с `ждёт:`, «в работе» без, «ждёт вас»."""
    tree.project("P")
    pd = "P/_Служебное/Планы/"
    tree.write(pd + "a.md", plan("в работе", ("x", " "), title="Работа-ждёт", ждёт="СТОП 1: прочитать отчёт"))
    tree.write(pd + "b.md", plan("в работе", ("x", " "), title="Работа"))
    tree.write(pd + "c.md", plan("ждёт вас", ("x", " "), title="Ждёт", ждёт="СТОП 1: прочитать отчёт"))
    tree.write(pd + "d.md", plan("в работе", ("x", " "), title="Работа-прочерк", ждёт="—"))   # «ничего не ждёт»
    tree.write(pd + "e.md", plan("в работе", ("x", " "), title="Работа-дефис", ждёт=" - "))
    d = tree.build()
    by = {x["t"]: x for x in d["tasks"]}
    w, j = by["Работа-ждёт"], by["Ждёт"]
    assert (w["next"], w["action"], w["atype"], w["minutes"], w["unblock"]) == \
           (j["next"], j["action"], j["atype"], j["minutes"], j["unblock"])
    assert [r["kind"] for r in w["reasons"]] == [r["kind"] for r in j["reasons"]] == ["wait"]
    for name in ("Работа", "Работа-прочерк", "Работа-дефис"):
        assert by[name]["next"] is None and not by[name]["reasons"] and by[name]["wait"] is None, name
    assert d["counts"]["wait"] == 2
    att = {r["задача"]: r for r in S.attention(d)}
    # «в работе» без сессии — строка «запустить» полосы «Нужно вам сейчас»
    assert set(att) == {"Работа-ждёт", "Ждёт", "Работа", "Работа-прочерк", "Работа-дефис"}
    assert att["Работа-ждёт"]["действие"] == att["Ждёт"]["действие"] == "СТОП 1: прочитать отчёт"
    assert att["Работа-ждёт"]["статус"] == "в работе"


def test_ждёт_вас_без_текста_при_всех_отмеченных_одно_состояние(tree):
    """Ревью шагов 1–2: причина, кнопка и «Сейчас» не расходятся — next verify, «Сейчас» к проверке."""
    t, p, _ = one_plan(tree, plan("ждёт вас", ("x", "x")))
    assert t["next"] == "verify" and p["now"]["kind"] == "ready" and p["now"]["text"] == "к проверке"
    assert not p["phase"]["stop"]
