# -*- coding: utf-8 -*-
"""Отрисовка монитора на демо в браузере: без ошибок скрипта, все разделы, данные 2.0 без новых полей (stranitsa.py)."""
import copy
import json
import subprocess
from html.parser import HTMLParser

import pytest

from pult_tree import S, backlog, plan
from stranitsa import NODE, PULT_JS, Page, needs_browser, page, render

DEMO = S.HERE.parent / "demo"
SECTIONS = ["Когда понадобитесь", "Нужно вам сейчас", "Скоро понадобитесь", "Агент работает", "Ждёт внешнего",
            "На стопе / отложено", "Сигналы автомата", "Проекты", "Бэклог"]
OPEN_ALL = "{ open: { lSig: true, proj: true, bl: true, debt: true } }"
NEW_TASK_FIELDS = ("lane", "lane_group", "lane_why", "next", "forecast", "bg", "soon", "wait_since", "wait_age", "debt",
                   "debt_marked", "debt_bad", "sessions", "queued", "reasons_extra")


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("демо")
    th, logs = S.prepare_demo(DEMO, out, S.load_config(DEMO, None, demo=True))
    return S.build(DEMO, th, demo=True, claude_projects=logs, state=out)


def as_v20(data):
    """Данные в форме сборщика 2.0: без очереди, живых сессий, долга, подсказки и новых полей задач."""
    d = copy.deepcopy(data)
    for k in ("queue", "live", "debt", "live_hint", "_сессии_панели", "now"):
        d.pop(k, None)
    for x in d["tasks"]:
        for k in NEW_TASK_FIELDS:
            x.pop(k, None)
    return d


@needs_browser
def test_демо_все_разделы_без_ошибок(demo, tmp_path):
    p = page(demo, tmp_path, state=OPEN_ALL, day="2026, 10, 16")
    assert p.heads() == SECTIONS
    assert "Платёжный календарь на скрипте" in p.section("Агент работает").text      # фон
    assert "Закрытие октября" in p.section("Скоро понадобитесь").text            # идёт ответ, вы — после шагов
    assert "Курсовые разницы" in p.section("Ждёт внешнего").text
    assert "Долг: 4" in p.root.text


@needs_browser
def test_данные_2_0_рисуются(demo, tmp_path):
    p = page(as_v20(demo), tmp_path, state=OPEN_ALL, day="2026, 10, 16")
    assert "Проекты" in p.heads()


@needs_browser
def test_подсказка_без_отметок(demo, tmp_path):
    d = copy.deepcopy(demo)
    d["live"] = [x for x in d["live"] if x.get("bg")]
    d["live_hint"] = S.LIVE_HINT
    assert "отслеживаются только фоновые задачи" in page(d, tmp_path, day="2026, 10, 16").section("Агент работает").text


@needs_browser
def test_демо_сейчас_из_данных(demo, tmp_path):
    """Демо собрано на свой день: шкала считает от data.now, а не от часов хоста (хост здесь — 16.10, 03:10 и 12:00)."""
    assert demo["demo"] and demo["now"][:10] != "2026-10-16"
    for at in ("12, 0", "3, 10"):
        (tmp_path / at[0]).mkdir()
        tl = page(demo, tmp_path / at[0], at=at).section("Когда понадобитесь")
        assert tl.one("nowl").attrs["style"] == "left: 0%;"
        hh, mm = int(demo["now"][11:13]), int(demo["now"][14:16])
        assert tl.all("tick-h")[0].text == f"{hh if mm == 0 else hh + 1}:00"      # деления — на целых часах от «сейчас»
        assert tl.one("my").all("tl-s"), "ваши действия демо не попали в окно шкалы"


# ── taskCmd рендерера и командаЗадачи вкладки (команды.js) — одно правило в двух рантаймах ─────────────────────
KOMANDY_JS = S.HERE.parent / "команды.js"
PROJ = {"n": "Факты", "path": "C:\\P\\Факты"}
F = "C:\\P\\Факты\\_Служебное\\Планы\\a.md"
REL = "_Служебное\\Планы\\a.md"

# (задача, ожидаемый id команды или None); путь в запросе — от папки проекта
CASES = [
    ({"id": "Ф/бл", "st": "бэклог", "file": F}, None),
    ({"id": "Ф/нет", "st": "в работе"}, None),
    ({"id": "Ф/c", "st": "в работе", "next": "close", "file": F}, "close"),
    ({"id": "Ф/д", "st": "ждёт вас", "next": "admit", "file": F}, "close"),
    ({"id": "Ф/v", "st": "в работе", "next": "verify", "file": F}, "verify"),
    ({"id": "Ф/w", "st": "ждёт вас", "next": "wait", "file": F}, "execute"),
    ({"id": "Ф/ч", "st": "черновик", "file": F}, "plan"),
    ({"id": "Ф/р", "st": "в работе", "file": F}, "execute"),
    ({"id": "Ф/у", "st": "утверждён", "file": F}, "execute"),
]
SKILL = {"close": "/cycle:close-task", "verify": "/cycle:verify", "plan": "/cycle:plan-task", "execute": "/cycle:execute"}

NODE_SCRIPT = r"""
require(process.argv[1]);                      // пульт.js кладёт Pult в globalThis
const { командаЗадачи } = require(process.argv[2]);
const items = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = items.map(([t, p]) => ({ pult: globalThis.Pult._test.taskCmd(t, p), tab: командаЗадачи(t, p) }));
process.stdout.write(JSON.stringify(out));
"""


def run_pairs(pairs):
    """[(задача, проект)] → [{pult: taskCmd, tab: командаЗадачи}] одним запуском node."""
    r = subprocess.run([NODE, "-e", NODE_SCRIPT, str(PULT_JS), str(KOMANDY_JS)],
                       input=json.dumps(pairs, ensure_ascii=False).encode("utf-8"), capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))


def run_node(tasks, proj=PROJ):
    return run_pairs([[t, proj] for t in tasks])


@pytest.mark.skipif(not NODE, reason="node не найден")
def test_taskCmd_все_ветки_и_совпадение_с_вкладкой():
    res = run_node([t for t, _ in CASES])
    for (task, want), got in zip(CASES, res):
        p = got["pult"]
        if want is None:
            assert p is None and got["tab"] is None, task
            continue
        assert p["id"] == want, (task, p)
        assert p["prompt"] == f"{SKILL[want]} {REL}", (task, p)
        assert p["task"] == task["id"]
        assert got["tab"] == p, (task, got["tab"], p)  # вкладка VS Code предлагает то же самое


@pytest.mark.skipif(not NODE, reason="node не найден")
def test_taskCmd_путь_вне_папки_проекта_целиком():
    t = {"id": "Ф/x", "st": "в работе", "file": "D:\\чужое\\план.md"}
    got = run_node([t])[0]
    assert got["pult"]["prompt"] == "/cycle:execute D:\\чужое\\план.md"
    assert got["tab"] == got["pult"]


# ── отрисовка тестового дерева ─────────────────────────────────────────────────────────────────────────────────
# все разделы открыты, чтобы отрисовались их тела; хранилище браузера не используется
TEST_HOST = ("Object.assign(Pult.browserHost(), { getState: () => ({ open: { lSig: true, proj: true, bl: true } }), "
             "setState: () => {} })")


def expected_prompts(data):
    """Команды всех задач данных; путь плана — от папки своего проекта (как в рендерере)."""
    projects = {p["n"]: p for p in data["projects"]}
    pairs = [[t, projects.get(t.get("p"))] for t in data["tasks"]]
    return {r["pult"]["prompt"] for r in run_pairs(pairs) if r["pult"]} if pairs else set()


def check(p, data):
    assert p.errors == [], f"ошибки скрипта страницы: {p.errors}"
    for s in SECTIONS:
        assert s in p.heads(), f"раздел «{s}» не отрисован (шапки: {p.heads()})"
    lines = [b.attrs["title"].splitlines() for b in p.root.all(tag="button") if b.attrs.get("title")]
    prompts = {ls[1].strip() for ls in lines if len(ls) > 1 and ls[1].startswith("/cycle:")}
    want = expected_prompts(data)
    assert prompts <= want, f"кнопки предлагают команды, которых нет у задач: {sorted(prompts - want)[:5]}"
    assert prompts or not want, "у задач есть команды, а кнопок с командами на странице нет"
    return prompts, want


def tree_data(tree):
    tree.project("Факты")
    tree.write("Факты/_Служебное/Планы/2026-10-01-a.md", plan("в работе", steps=("x", " ")))
    tree.write("Факты/_Служебное/Планы/2026-10-02-b.md", plan("в работе", steps=("x", "x"), title="Готовый"))
    tree.write("Факты/_Служебное/Планы/2026-10-03-c.md", plan("ждёт вас", steps=("x", " "), title="Допуск",
                                                               **{"ждёт": "допуск к выдаче"}))
    tree.write("Факты/_Служебное/Бэклог.md", backlog(("Строка бэклога", "P2", "", "2026-10-01", "")))
    return tree.build()


@needs_browser
@pytest.mark.skipif(not NODE, reason="node не найден")
def test_отрисовка_тестового_дерева(tree, tmp_path):
    data = tree_data(tree)
    prompts, want = check(Page(render(data, tmp_path, host=TEST_HOST)), data)
    # в дереве все задачи видны (личных проектов нет): кнопки — ровно команды задач
    assert prompts == want and {p.split(" ")[0] for p in want} == {"/cycle:execute", "/cycle:verify", "/cycle:close-task"}


# ── «в работе» с непустым `ждёт:` ──────────────────────────────────────────────────────────────────────────────
@needs_browser
@pytest.mark.skipif(not NODE, reason="node не найден")
def test_в_работе_с_ждёт_в_группе_решить(tree, tmp_path):
    """Строка ищется по месту: div.row.r-ln под шапкой «Нужно вам сейчас», а не слово где-то на странице."""
    tree.project("Факты")
    pd = "Факты/_Служебное/Планы/"
    tree.write(pd + "2026-10-01-a.md", plan("в работе", steps=("x", " "), title="Работа со стопом",
                                            **{"ждёт": "СТОП 1: ключ доступа; СТОП 2: регламент согласован"}))
    tree.write(pd + "2026-10-02-b.md", plan("в работе", steps=("x", " "), title="Работа без стопа"))
    data = tree.build()
    p = Page(render(data, tmp_path, host=TEST_HOST))
    check(p, data)
    att = [r.all("tt")[0].text.strip() for r in p.section("Нужно вам сейчас").all("row") if "r-ln" in r.cls and r.all("tt")]
    assert att == ["Работа со стопом", "Работа без стопа"], att      # решить, затем запустить


NEXT_SCRIPT = r"""
require(process.argv[1]);
const items = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(items.map(t => globalThis.Pult._test.nextOf(t))));
"""


@pytest.mark.skipif(not NODE, reason="node не найден")
def test_полоса_фаз_плана_в_работе_с_ждёт_без_стопа():
    """Значок плана — «ждёт» (синий), но полоса фаз и подпись — «в работе», без СТОПа; у «ждёт вас» — СТОП."""
    tasks = [{"st": "в работе", "next": "wait", "wait": "СТОП 1: ключ"},
             {"st": "ждёт вас", "next": "wait", "wait": "СТОП 1: ключ"},
             {"st": "ждёт вас", "next": None},
             {"st": "в работе", "next": None}]
    r = subprocess.run([NODE, "-e", NEXT_SCRIPT, str(PULT_JS)], input=json.dumps(tasks, ensure_ascii=False).encode("utf-8"),
                       capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    got = json.loads(r.stdout.decode("utf-8"))
    assert got[0] == {"ic": "wait", "txt": "в работе", "ph": 1, "stop": False}
    assert got[1]["txt"] == "СТОП" and got[1]["stop"] is True
    assert got[2]["txt"] == "СТОП" and got[2]["stop"] is True
    assert got[3]["ic"] is None and got[3]["txt"] == "в работе" and not got[3].get("stop")


# ── технический долг: строка в шкале «Нужно вам», не плитка ───────────────────────────────────────────────────
class Places(HTMLParser):
    """Элементы по месту: плитки div.meter верхнего ряда, строка div.debt и её родительская плитка, раскрытие
    div.debt-x, чипы долга в строках бэклога (div.row.r-bli > span.chip.debt), полоса выбора div.debtsel."""

    def __init__(self):
        super().__init__()
        self.stack, self.meters, self.debt, self.debt_x, self.bl_chips = [], [], [], 0, []
        self.weeks, self.dps = 0, []      # столбики div.wk и прямоугольники проектов div.dtile внутри раскрытия div.debt-x
        self.tiles, self.debtsel = [], 0  # классы прямоугольников; полоса «Долг проекта …» в «Бэклоге»
        self._in = None

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if tag in ("br", "img", "input", "path", "i"):
            return
        self.stack.append((tag, cls))
        if tag == "div" and "meter" in cls:
            self.meters.append(cls)
        if tag == "div" and "debt" in cls:
            parent = next((c for t, c in reversed(self.stack[:-1]) if t == "div" and "meter" in c), None)
            self.debt.append({"parent": parent, "text": ""})
            self._in = len(self.stack)
        if tag == "div" and "debt-x" in cls:
            self.debt_x += 1
        in_x = any(t == "div" and "debt-x" in c for t, c in self.stack[:-1])
        if in_x and tag == "div" and "wk" in cls:
            self.weeks += 1
        if in_x and tag == "div" and "dtile" in cls:
            self.dps.append("")
            self.tiles.append(cls)
        if tag == "div" and "debtsel" in cls:
            self.debtsel += 1
        if tag == "span" and "chip" in cls and "debt" in cls and any("r-bli" in c for t, c in self.stack[:-1]):
            self.bl_chips.append(cls)

    def handle_endtag(self, tag):
        # закрывающий тег снимает стек до своего открывающего: пустые и самозакрытые (path, br) в стек не кладутся
        if not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            if self._in == len(self.stack):
                self._in = None
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if self._in is not None and self.debt:
            self.debt[-1]["text"] += data
        if self.dps and any(t == "div" and "dtile" in c for t, c in self.stack) and any("tt" in c for t, c in self.stack[-1:]):
            self.dps[-1] += data


def debt_tree(tree):
    tree.project("Факты")
    tree.project("Обзор")
    tree.write("Обзор/_Служебное/Бэклог.md", "# Бэклог\n\n| Задача | Приоритет | Срок | Создана | Примечание | Долг |\n"
               "|---|---|---|---|---|---|\n| Мелочь | P3 | | 2026-10-10 | | н · 2027-01-01 |\n")
    # история двух прошлых недель — ветка столбиков, а не «по неделям позже»
    tree.write(S.DEBT_FILE, json.dumps({"недели": [{"неделя": w, "индекс": i, "долгов": 1, "просрочено": 0, "долги": []}
                                                   for w, i in (("2026-09-28", 2), ("2026-10-05", 3))]}))
    rows = ["| Задача | Приоритет | Срок | Создана | Примечание | Долг |", "|---|---|---|---|---|---|",
            "| Сверка отчёта | P2 | | 2026-10-01 | | в · 2026-10-14 · выпуск отчёта |",
            "| Кодировки | P3 | | 2026-10-01 | | с · 2027-01-15 |",
            "| Идея | P3 | | 2026-10-01 | | |"]
    tree.write("Факты/_Служебное/Бэклог.md", "# Бэклог\n\n" + "\n".join(rows) + "\n")
    return tree.build(долг={"файл": str(tree.root / S.DEBT_FILE), "недель": 12})


@needs_browser
@pytest.mark.skipif(not NODE, reason="node не найден")
@pytest.mark.parametrize("open_debt", [False, True], ids=["свёрнуто", "раскрыто"])
def test_долг_строкой_в_нужно_вам_не_плиткой(tree, tmp_path, open_debt):
    data = debt_tree(tree)
    # раскрыт и проект в «Бэклоге»: строки видны и в группе «Устарели», и под проектом
    host = TEST_HOST.replace("bl: true }", f"bl: true, debt: {str(open_debt).lower()} }}, xb: {{ 'Факты': true }}")
    assert host != TEST_HOST
    html = render(data, tmp_path, host=host)
    pl = Places()
    pl.feed(html)
    (tmp_path / "б").mkdir()
    base = Places()
    base.feed(render(dict(data, debt=None), tmp_path / "б", host=TEST_HOST))
    assert len(pl.meters) == len(base.meters), "строка долга добавила плитку"
    assert not any("debt" in c for c in pl.meters), "плитки debt быть не должно"
    assert len(pl.debt) == 1 and pl.debt[0]["parent"] == ["meter"], pl.debt    # в шкале «Нужно вам» (первая, класс meter)
    assert pl.debt[0]["text"].strip().startswith("Долг: 3 · просрочен 1 · за неделю +3/−0")
    assert pl.debt_x == (1 if open_debt else 0)
    # раскрыто: три недели столбиками, проекты прямоугольниками по убыванию индекса (Факты 6+2=8, Обзор 1);
    # цвет — худший случай: у Фактов просрочен «в», у Обзора просрочки нет; списка проектов div.dp больше нет
    assert (pl.weeks, pl.dps) == ((3, ["Факты", "Обзор"]) if open_debt else (0, []))
    if open_debt:
        assert "crit" in pl.tiles[0] and "ok" in pl.tiles[1], pl.tiles
        assert 'class="dp"' not in html and 'class="dps"' not in html
    assert pl.debtsel == 0
    # «Сверка отчёта» устарела (P2, 15 дн.) — в группе «Устарели» и под проектом; «Кодировки» — под проектом; «Идея» без чипа
    assert pl.bl_chips == [["chip", "debt", "crit"], ["chip", "debt", "crit"], ["chip", "debt"]]
    check(Page(html), data)


@needs_browser
def test_щелчок_по_проекту_долга_показывает_его_строки_с_долгом(tree, tmp_path):
    # состояние после щелчка по прямоугольнику «Факты»: в «Бэклоге» полоса выбора и только строки Фактов с долгом
    data = debt_tree(tree)
    host = TEST_HOST.replace("bl: true }", "bl: true, debt: true }, debtP: 'Факты'")
    assert host != TEST_HOST
    html = render(data, tmp_path, host=host)
    pl = Places()
    pl.feed(html)
    assert pl.debtsel == 1
    assert pl.bl_chips == [["chip", "debt", "crit"], ["chip", "debt"]]    # «Сверка отчёта», «Кодировки»; «Идеи» и Обзора нет
    p = Page(html)
    text = p.root.text
    assert "Долг проекта Факты: строк 2" in text and "Идея" not in text and "Мелочь" not in text
    assert p.errors == []
