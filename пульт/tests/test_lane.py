# -*- coding: utf-8 -*-
"""Полоса плана и живые сессии."""
import datetime as dt
import json

import pytest

from pult_tree import S, backlog, plan, task

NOW = dt.datetime(2026, 10, 16, 12, 0)      # сборка за тестовый день считает «сейчас» полднем
PLANS = "_Служебное/Планы"
EXTERNAL = ["Борис", "Глеб", "СТО"]          # имена внешних участников — настройка «внешнее» (в пороги.json пусто)


def lane(tree, text, name="p.md", **th):
    tree.project("П")
    tree.write(f"П/{PLANS}/{name}", text)
    x = next(t for t in tree.build(**th)["tasks"] if t["st"] != "бэклог")
    return x["lane"], x["lane_group"]


# ── полоса без живой сессии: статус × ждёт × шаги ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text, want", [
    (plan("черновик"), ("parked", None)),
    (plan("отложен"), ("parked", None)),
    (plan("отложен", ("x", "x")), ("parked", None)),
    (plan("утверждён", (" ",)), ("now", "start")),
    (plan("в работе"), ("now", "start")),                                           # решение 4: без сессии не работает
    (plan("в работе", ("x", "x")), ("now", "check")),
    (plan("в работе", ("x", "x")) + "\n## Отклонения\n- 2026-10-16, /cycle:verify — чисто\n", ("now", "check")),
    (plan("ждёт вас"), ("now", "decide")),
    (plan("ждёт вас", ждёт="СТОП 2: посмотреть страницы"), ("now", "decide")),
    (plan("в работе", ждёт="СТОП 2: посмотреть страницы"), ("now", "decide")),
    (plan("ждёт вас", ждёт="допуск к выдаче"), ("now", "check")),
    (plan("в работе", ждёт="—"), ("now", "start")),
])
def test_полоса_без_сессии(tree, text, want):
    assert lane(tree, text) == want


@pytest.mark.parametrize("wait", [
    "внешнее — ответ заказчика",
    "проверка СТО (сертификат, /v1/health)", "тест у Бориса", "письмо Глебу", "замер A/B ~14.11", "~ 2.12 придут данные",
    "замер показов ~14.11 (шаг 8)",
    "ответ от поставщика по ставкам",
    "ставка и срок — от заказчика",
    "ответы экономиста по анкете",
    "проверка с сервисом — Борис (шаг 9)",
    "ждём слова Борису",
    "перевыгрузка витрины прочих расходов",
])
def test_внешнее_по_словарю(tree, wait):
    assert lane(tree, plan("ждёт вас", ждёт=wait), внешнее=EXTERNAL) == ("external", None)


@pytest.mark.parametrize("wait", [
    "СТОП 1: просмотр записки и макета",
    "ответить на вопросы формы",                  # «ответить» — действие пользователя, а не «ответ от»
    "СТОП 9.6 — открыть pbip",                    # номер СТОПа — не дата
    "решение по версии 3.10",
    "СТОП 4 — push ветки и проверка экономистами; выверка статей",
    "согласовать методику; вопросы экономисту",
    "«ок» на правки; замер ~14.11",
    "допуск к выдаче, внешнее согласование получено",
    "прочитать отчёт (~1.5 часа)", "вычитка записки, ~2.5 ч", "вычитка ~2.10 ч", "посмотреть сумму ~12.5 млн", "посмотреть сумму ~12.10 млн",
    "стопка писем — текст", "сто страниц текста", "ваш просмотр Борисоглебского лота",
])
def test_ваше_не_уходит_во_внешнее(tree, wait):
    assert lane(tree, plan("ждёт вас", ждёт=wait), внешнее=EXTERNAL)[0] == "now"


def test_словарь_внешнего_из_порогов(tree):
    assert lane(tree, plan("ждёт вас", ждёт="слово Сидорова"), внешнее=["Сидоров"]) == ("external", None)


def test_бэклог_в_полосе_только_просроченный(tree):
    tree.project("П")
    tree.write("П/_Служебное/Бэклог.md", backlog(["Просрочено", "P2", "2026-10-01", "2026-10-10", ""],
                                               ["Потом", "P2", "2026-12-01", "2026-10-10", ""]))
    d = tree.build()
    assert (task(d, "Просрочено")["lane"], task(d, "Просрочено")["lane_group"]) == ("now", "backlog")
    assert task(d, "Потом")["lane"] is None


def test_каждый_открытый_план_ровно_в_одной_полосе(tree):
    tree.project("П")
    for i, st in enumerate(sorted(S.OPEN_STATUSES)):
        tree.write(f"П/{PLANS}/{i}.md", plan(st, title=f"План {st}"))
    d = tree.build()
    assert {t["lane"] for t in d["tasks"]} <= {"now", "running", "external", "parked"}
    assert len(d["tasks"]) == len(S.OPEN_STATUSES)


# ── живые сессии ────────────────────────────────────────────────────────────────────────────────────────────────
class Live:
    """Временные `старт-*.txt` и журналы сессий."""

    def __init__(self, tree):
        self.root, self.state, self.logs = tree.root, tree.root / "_состояние", tree.root / "_журналы" / "папка"
        self.state.mkdir()
        self.logs.mkdir(parents=True)

    @property
    def th(self):
        return {"живые": {"старты": str(self.state), "журналы": str(self.logs.parent), "часов": 2}}

    def start(self, sid, minutes=5, cwd=None):
        t = (NOW - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")
        (self.state / f"старт-{sid}.txt").write_text(t + (f"\n{self.root / cwd}" if cwd else ""), encoding="utf-8")

    def log(self, sid, *rows, cwd=None):
        text = "\n".join(json.dumps({"uuid": f"{sid}{i}", "timestamp": f"2026-10-16T08:{i:02d}:00.000Z",
                                     **({"cwd": str(self.root / cwd)} if cwd else {}), **r}, ensure_ascii=False)
                         for i, r in enumerate(rows))
        (self.logs / f"{sid}.jsonl").write_text(text + "\n", encoding="utf-8")

    def tool(self, name, **inp):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}

    def edit(self, rel):
        return self.tool("Edit", file_path=str(self.root / rel), old_string="a", new_string="b")


@pytest.fixture
def live(tree):
    tree.project("П")
    tree.write(f"П/{PLANS}/2026-10-01-a.md", plan("в работе", title="План А"))
    return Live(tree)


def lanes(tree, live):
    return {t["t"]: (t["lane"], t["live"]) for t in tree.build(**live.th)["tasks"]}


def test_живая_сессия_правит_план(tree, live):
    live.start("s1")
    live.log("s1", live.edit(f"П/{PLANS}/2026-10-01-a.md"))
    assert lanes(tree, live) == {"План А": ("running", "уверенно")}


def test_план_из_самой_сессии_а_не_единственный(tree, live):
    """Ловушка макета: в проекте единственный «в работе» — А, но сессия правит Б, который ждёт вас."""
    tree.write(f"П/{PLANS}/2026-10-02-b.md", plan("ждёт вас", title="План Б", ждёт="СТОП 1: показать"))
    live.start("s1")
    live.log("s1", live.edit(f"П/{PLANS}/2026-10-02-b.md"), cwd="П")
    assert lanes(tree, live) == {"План А": ("now", None), "План Б": ("now", "уверенно")}


def test_единственный_в_работе_запасной_путь(tree, live):
    live.start("s1", cwd="П")
    live.log("s1", live.tool("Read", file_path=str(live.root / "П/код.py")))
    assert lanes(tree, live) == {"План А": ("running", "вероятно")}


def test_два_в_работе_план_не_угадывается(tree, live):
    tree.write(f"П/{PLANS}/2026-10-02-b.md", plan("в работе", title="План Б"))
    live.start("s1", cwd="П")
    d = tree.build(**live.th)
    assert {t["lane"] for t in d["tasks"]} == {"now"}
    assert [(s["p"], s["plan"]) for s in d["live"]] == [("П", None)]


def test_папка_сессии_из_журнала_без_второй_строки(tree, live):
    live.start("s1")
    live.log("s1", live.tool("Read", file_path="x"), cwd="П/подпапка")
    assert lanes(tree, live) == {"План А": ("running", "вероятно")}


@pytest.mark.parametrize("minutes, alive", [(1, True), (119, True), (121, False), (-5, False)])
def test_сессия_жива_два_часа(tree, live, minutes, alive):
    live.start("s1", minutes=minutes, cwd="П")
    assert lanes(tree, live)["План А"][0] == ("running" if alive else "now")


def test_готовый_план_с_живой_сессией_работает(tree, live):
    tree.write(f"П/{PLANS}/2026-10-01-a.md", plan("в работе", ("x", "x"), title="План А"))
    live.start("s1")
    live.log("s1", live.edit(f"П/{PLANS}/2026-10-01-a.md"))
    assert lanes(tree, live) == {"План А": ("running", "уверенно")}


@pytest.mark.parametrize("text, want", [
    (plan("утверждён", title="План А"), "running"),
    (plan("черновик", title="План А"), "parked"),
    (plan("отложен", title="План А"), "parked"),
    (plan("в работе", title="План А", ждёт="СТОП 1: показать"), "now"),          # ждёт вас сильнее живой сессии
    (plan("ждёт вас", title="План А", ждёт="внешнее — ответ"), "external"),
    (plan("ждёт вас", title="План А", ждёт="допуск к выдаче"), "now"),
])
def test_статусы_с_живой_сессией(tree, live, text, want):
    tree.write(f"П/{PLANS}/2026-10-01-a.md", text)
    live.start("s1")
    live.log("s1", live.edit(f"П/{PLANS}/2026-10-01-a.md"))
    assert lanes(tree, live) == {"План А": (want, "уверенно")}


def test_относительный_путь_из_чужой_папки(tree, live):
    """Ловушка шага 3: команда правит план из подпапки — проект брался из последней папки cwd."""
    live.start("s1")
    live.log("s1", live.tool("Bash", command=f'cd /c/П && git add "{PLANS}/2026-10-01-a.md"'), cwd="П/пульт/project")
    assert lanes(tree, live) == {"План А": ("running", "уверенно")}


def test_неизвестный_план_не_портит_проект(tree, live):
    tree.write(f"П/{PLANS}/2026-10-02-b.md", plan("в работе", title="План Б"))
    live.start("s1", cwd="П")
    live.log("s1", live.edit(f"временный/{PLANS}/z.md"), cwd="П")
    assert [(s["p"], s["plan"]) for s in tree.build(**live.th)["live"]] == [("П", None)]


def test_сессия_закрытого_плана_чужой_не_занимает(tree, live):
    tree.write(f"П/{PLANS}/2026-10-02-b.md", plan("закрыт", title="План Б"))
    live.start("s1", cwd="П")
    live.log("s1", live.edit(f"П/{PLANS}/2026-10-02-b.md"))
    assert lanes(tree, live) == {"План А": ("now", None)}


@pytest.mark.parametrize("text, why", [
    (plan("в работе"), "запустить — «продолжай»"),
    (plan("ждёт вас", ждёт="СТОП 2: посмотреть"), "СТОП 2: посмотреть"),
    (plan("ждёт вас", ждёт="перевыгрузка витрины"), "перевыгрузка витрины"),
    (plan("черновик"), "черновик — утвердить план"),
    (plan("отложен"), "отложен"),
    (plan("в работе", ("x",)), "запустить /cycle:verify"),
])
def test_причина_полосы(tree, text, why):
    tree.project("П")
    tree.write(f"П/{PLANS}/p.md", text)
    assert tree.build()["tasks"][0]["lane_why"] == why


def test_чужая_папка_и_битые_файлы_не_роняют(tree, live):
    live.start("s1")
    (live.state / "старт-s2.txt").write_text("не время", encoding="utf-8")
    (live.state / "старт-s3.txt").write_text("", encoding="utf-8")
    (live.logs / "s1.jsonl").write_text('{"cwd": "C:\\\\Другое"}\nне json\n', encoding="utf-8")
    d = tree.build(**live.th)
    assert d["live"] == []
    assert lanes(tree, live) == {"План А": ("now", None)}


def test_нет_папки_состояния(tree):
    tree.project("П")
    assert tree.build(живые={"старты": str(tree.root / "нет"), "журналы": str(tree.root / "нет"), "часов": 2})["live"] == []
