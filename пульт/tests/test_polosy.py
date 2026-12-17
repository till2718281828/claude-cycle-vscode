# -*- coding: utf-8 -*-
"""Шкала и полосы состояний на странице монитора.

Элементы ищутся по месту: раздел по шапке, строка — по классу внутри раздела, ячейка — по номеру колонки.
«Сейчас» страницы — 2026-10-16 12:00, как у сборки тестового дерева.
"""
import json
import subprocess

import pytest

from pult_tree import S, backlog, plan
from stranitsa import NODE, PULT_JS, Page, needs_browser, render
from stranitsa import page as _page
from test_prognoz import PLANS, doc, live, past

LANES = {"Нужно вам сейчас": "now", "Скоро понадобитесь": "soon", "Агент работает": "running", "Ждёт внешнего": "external", "На стопе / отложено": "parked"}

MEASURE = ("(setTimeout(() => { const d = document.createElement('pre'); d.id = 'heights'; d.textContent = JSON.stringify("
           "[...document.querySelectorAll('.r-ln, .tl-r')].map(e => [e.className + ' ' + e.textContent.slice(0, 40), Math.round(e.getBoundingClientRect().height),"
           " e.querySelector('.c3') ? Math.round(e.querySelector('.c3').getBoundingClientRect().width) : 0])); document.body.append(d); }, 50), %s)")


def page(data, tmp_path, state="{}", measure=False, at="12, 0", width=None):
    """Страница на 16.10 в момент at; measure — высоты строк и ширина колонки задачи в <pre id="heights">."""
    if not measure:
        return _page(data, tmp_path, state=state, at=at, width=width)
    host = ("Object.assign(Pult.browserHost(), { now: () => new Date(2026, 9, 16, %s), getState: () => (%s), setState: () => {}, "
            "resumed: () => true, reload: null })" % (at, state))
    p = Page(render(data, tmp_path, host=MEASURE % host, width=width))
    assert p.errors == []
    return p


def build(tree, *plans, **th):
    tree.project("П")
    tree.write(f"П/{PLANS}/2026-01-01-old.md", past())
    for i, (name, text) in enumerate(plans):
        tree.write(f"П/{PLANS}/{name}.md", text)
    return tree.build(**th)


STOP = doc("- [x] **Шаг 1. А** — к.", "- [ ] **СТОП 1: показ** Блокирован: шаг 1.", "- [ ] **Шаг 2. Б** — к. Блокирован: СТОП 1.", title="Со стопом", ждёт="СТОП 1: показ")
RUN = doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к.", "- [ ] **СТОП 1: смотр** Блокирован: шаг 2.", "- [ ] **Шаг 3. В** — к. Блокирован: СТОП 1.", title="Идёт")


def everything(tree):
    """План в каждой полосе, строка бэклога с просрочкой и черновик."""
    tree.write("П/_Служебное/Бэклог.md", backlog(("Старый долг", "P1", "2026-10-01", "2026-10-01", "")))
    return build(tree, ("2026-10-10-p", RUN), ("2026-10-11-s", STOP), ("2026-10-12-v", plan("в работе", ("x", "x"), title="К проверке")),
                 ("2026-10-13-z", plan("в работе", ("x", " "), title="Стоит")), ("2026-10-14-e", plan("ждёт вас", ("x", " "), title="Внешнее", ждёт="ответ от Бориса")),
                 ("2026-10-15-d", plan("черновик", (" ",), title="Черновик")), **live(tree, minutes=1))


@needs_browser
def test_каждый_план_в_своей_полосе(tree, tmp_path):
    data = everything(tree)
    p = page(data, tmp_path, "{ more: { backlog: true } }")
    shown = {t: lane for head, lane in LANES.items() for _, t, _ in p.rows(head)}
    want = {t["t"]: t["lane"] for t in data["tasks"] if t["lane"]}
    assert shown == want and set(want.values()) == set(LANES.values()) - {"running"}
    for head, lane in LANES.items():
        n = int(p.section(head).one("sh").one("badge").text)
        assert n == sum(x["lane"] == lane and x["st"] != "бэклог" for x in data["tasks"]), head
    groups = [e.attrs["data-group"] for e in p.section("Нужно вам сейчас").all("ln-g")]
    assert groups == ["check", "decide", "start", "backlog"]


@needs_browser
def test_строки_полос(tree, tmp_path):
    data = everything(tree)
    for t in data["tasks"]:
        # публичный сборщик берёт сессии планов из того же журнала, что и живые сессии; строка ниже — без указателя сессий
        t.pop("sessions", None)
    p = page(data, tmp_path, "{}")
    now = {t: (w) for _, t, w in p.rows("Нужно вам сейчас")}
    assert now == {"К проверке": "запустить /cycle:verify", "Со стопом": "СТОП 1: показ", "Стоит": "запустить — «продолжай»"}   # бэклог свёрнут
    soon = p.section("Скоро понадобитесь").one("r-ln")
    f = next(t for t in data["tasks"] if t["t"] == "Идёт")["forecast"]
    assert soon.one("c4").all(tag="b")[0].text == f"вы нужны ≈{f['need']['at'][11:]} "
    assert soon.one("wt").text.startswith(f"не позже {f['need']['p85'][11:]} · СТОП 1: смотр")
    assert soon.one("c9").text == f"проверка ≈{f['eta_p50'][11:]}, не позже {f['eta_p85'][11:]}"
    assert soon.one("c11").text == "●" and soon.one("c0").text == ""      # указателя сессий в дереве нет
    row = next(r for r in p.section("Нужно вам сейчас").all("r-ln") if r.all("c3")[0].text == "Стоит")
    assert row.one("c9").text.endswith("после запуска") and row.one("c6").text == "1 мин" and row.one("c11").text == ""
    cmds = {b.attrs["title"].splitlines()[1].split()[0] for r in p.root.all("r-ln") for b in r.all("ab") if "\n" in b.attrs.get("title", "")}
    assert cmds == {"/cycle:execute", "/cycle:verify", "/cycle:plan-task"}


@needs_browser
def test_старых_разделов_нет_списки_свёрнуты(tree, tmp_path):
    p = page(everything(tree), tmp_path)
    heads = [s.one("t").text for s in p.root.all("sec")]
    assert heads == ["Когда понадобитесь", *LANES, "Сигналы автомата", "Проекты", "Бэклог"]
    assert [s.one("t").text for s in p.root.all("sec") if "closed" in s.cls] == ["Сигналы автомата", "Проекты", "Бэклог"]


@needs_browser
def test_строки_в_одну_линию(tree, tmp_path):
    data = everything(tree)
    for t in data["tasks"]:
        t["t"] += " — очень длинное название, которое никак не помещается в колонку задачи и должно обрезаться" * 2
        t["lane_why"] = (t["lane_why"] or "") + " и очень длинное пояснение, что именно нужно сделать" * 4
    p = page(data, tmp_path, "{ more: { backlog: true }, xs: { 'П/2026-10-10-p': true } }", measure=True)
    heights = json.loads(next(e for e in p.root.all(tag="pre") if e.attrs.get("id") == "heights").text)
    assert len(heights) > 10 and [x for x in heights if x[1] not in (20, 22, 24, 26)] == []


@needs_browser
def test_шкала_строка_плана(tree, tmp_path):
    tree.dirty["П"] = 0                                     # есть git: дата плана — 15.10, а не время файла
    data = everything(tree)
    p = page(data, tmp_path)
    tl = p.section("Когда понадобитесь")
    ids = [r.attrs["data-id"] for r in tl.all("tl-r") if "data-id" in r.attrs]
    assert ids[0] == "П/2026-10-10-p" and set(ids) == {"П/2026-10-10-p", "П/2026-10-11-s", "П/2026-10-12-v"}      # простаивающий — не на шкале
    run = next(r for r in tl.all("tl-r") if r.attrs.get("data-id") == ids[0])
    assert [[c for c in e.cls if c != "tl-s"][0] for e in run.all("tl-s")] == ["run", "me", "after", "tail"]
    # очередь — сверху вниз по строкам: «К проверке» готов с 12:00, но ждёт СТОПа верхней строки — отрезок hold у него
    chk = next(r for r in tl.all("tl-r") if r.attrs.get("data-id") == "П/2026-10-12-v")
    assert [[c for c in e.cls if c != "tl-s"][0] for e in chk.all("tl-s")][:2] == ["hold", "me"]
    assert [e.text for e in run.all("tl-m")] == ["◆", "✓"]
    assert run.one("tl-n").text == "2 ш. · ◆ 1 · вы " + f"{next(t for t in data['tasks'] if t['id'] == ids[0])['forecast']['mine']} мин"
    my = tl.one("my")
    assert len(my.all("tl-s")) == len(data["queue"]) == 3
    assert "3 действия" in my.one("tl-n").text
    assert tl.one("nowl").attrs["style"] == "left: 0%;"


@needs_browser
def test_порядок_строк_шкалы_по_последней_активности(tree, tmp_path):
    """Сверху план с самой поздней активностью; дата без времени раньше того же дня со временем; без даты — внизу."""
    data = build(tree, *[(f"2026-10-1{i}-s", STOP.replace("Со стопом", f"План {i}")) for i in range(5)])
    for i, active in enumerate(["2026-10-14", "2026-10-16 11:50", None, "2026-10-14 08:00", "2026-10-09 23:00"]):
        next(t for t in data["tasks"] if t["t"] == f"План {i}")["active"] = active
    rows = [r for r in page(data, tmp_path).section("Когда понадобитесь").all("tl-r") if "data-id" in r.attrs]
    assert [r.one("tt").text for r in rows] == ["План 1", "План 3", "План 0", "План 4", "План 2"]
    assert "последняя активность: 11:50" in rows[0].one("tl-l").attrs["title"]
    assert "последняя активность: 14.10" in rows[2].one("tl-l").attrs["title"]


@needs_browser
def test_шкала_окно_24_часа_и_за_окном(tree, tmp_path):
    data = everything(tree)
    x = next(t for t in data["tasks"] if t["t"] == "Идёт")["forecast"]
    x["eta_p50"], x["eta_p85"] = "2026-10-17 09:00", "2026-10-17 11:00"
    (tmp_path / "а").mkdir()
    (tmp_path / "б").mkdir()
    row = lambda p: next(r for r in p.root.all("tl-r") if r.attrs.get("data-id") == "П/2026-10-10-p")
    short, day = page(data, tmp_path / "а"), page(data, tmp_path / "б", "{ win: 24 }")
    assert row(short).one("tl-o").text == "✓ завтра 09:00 →" and row(day).all("tl-o") == []
    assert len(short.section("Когда понадобитесь").all("tick-h")) == 7 and len(day.section("Когда понадобитесь").all("tick-h")) == 13
    assert len(short.root.all("night")) == 0 and len(day.root.all("night")) == 1        # 12:00–18:00 без ночи
    assert day.root.one("night").attrs["style"] == "left: 41.67%; width: 25%;"             # 22:00–04:00 из суток с 12:00


@needs_browser
def test_фильтр_личных_и_выбор_проекта(tree, tmp_path):
    """Скрытое фильтром занимает вашу очередь: на сводной строке штрихом, строк и полос не даёт."""
    tree.project("Личное")
    tree.write(f"Личное/{PLANS}/2026-10-10-c.md", doc("- [ ] **СТОП 1: личное** Блокирован: —.", "- [ ] **Шаг 1. А** — к. Блокирован: СТОП 1.", title="Личный", ждёт="СТОП 1: личное"))
    data = build(tree, ("2026-10-11-s", STOP), личные=["Личное"])
    for name in "абв":
        (tmp_path / name).mkdir()
    work = page(data, tmp_path / "а", "{ personal: false, work: true }")
    both = page(data, tmp_path / "б", "{ personal: true, work: true }")
    one = page(data, tmp_path / "в", "{ personal: true, work: true, sel: ['Личное'] }")
    names = lambda p: {t for _, t, _ in p.rows("Нужно вам сейчас")}
    hid = lambda p: ["hid" in e.cls for e in p.section("Когда понадобитесь").one("my").all("tl-s")]
    assert (names(work), sorted(hid(work))) == ({"Со стопом"}, [False, True])
    assert (names(both), hid(both)) == ({"Со стопом", "Личный"}, [False, False])
    assert (names(one), sorted(hid(one))) == ({"Личный"}, [False, True])
    assert "скрыто фильтром" in work.section("Когда понадобитесь").one("sum").text
    assert len(one.root.all("selbar")) == 1 and work.root.all("selbar") == []


@needs_browser
def test_сессии_плана_подчинёнными_строками(tree, tmp_path):
    data = everything(tree)
    x = next(t for t in data["tasks"] if t["t"] == "Идёт")
    x["sessions"] = [
        {"sid": "a", "role": "выполнение", "start": "2026-10-16T08:00:00Z", "end": "2026-10-16T09:30:00Z", "at": "", "minutes": 75, "prompt": "продолжай", "cwd": "", "steps": ["1", "2", "3", "5"], "live": True},
        {"sid": "b", "role": "план", "start": "2026-10-10T08:00:00Z", "end": "2026-10-10T08:40:00Z", "at": "", "minutes": 40, "prompt": "правка", "cwd": "", "steps": [], "live": False}]
    x["session"] = x["live_sid"] = "a"
    p = page(data, tmp_path, "{ xs: { 'П/2026-10-10-p': true } }")
    kids = [r for r in p.section("Скоро понадобитесь").all("r-ln") if "kid" in r.cls]
    assert [(k.one("c2").text, k.one("c3").text, k.one("c4").text, k.one("c6").text, k.one("c11").text) for k in kids] == [
        ("выполнение", "«продолжай»", "шаги 1–3, 5 ✓", "1 ч 15 м", "●"), ("план", "«правка»", "правка плана", "40 м", "↗")]
    assert [len(k.one("c8").all("day")) for k in kids] == [1, 1]


BROWSER = r"""
require(process.argv[1]);
const got = [];
globalThis.document = { querySelector: () => null, createElement: () => ({ remove() {} }), body: { append() {} } };
Object.defineProperty(globalThis, 'navigator', { value: { clipboard: { writeText: t => { got.push(t); return Promise.resolve(); } } }, configurable: true });
const host = globalThis.Pult.browserHost();
const A = '3b40d1ea-d6d8-4026-829b-cedead6a0eb7';
host.openSession({ sid: A, cwd: "c:\\P\\О'Брайен[1]\n" });
host.openSession({ sid: A, cwd: "P\u2019; Write-Output X; \u2018\u0085" });
host.openSession({ sid: A, cwd: '' });
host.openSession({ sid: A + '; calc', cwd: '' });
process.stdout.write(JSON.stringify(got));
"""


@pytest.mark.skipif(not NODE, reason="node не найден")
def test_в_браузере_команда_сессии_в_буфер():
    r = subprocess.run([NODE, "-e", BROWSER, str(PULT_JS)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    resume = "claude --resume 3b40d1ea-d6d8-4026-829b-cedead6a0eb7"
    assert json.loads(r.stdout.decode("utf-8")) == [f"Set-Location -LiteralPath 'c:\\P\\О''Брайен[1]'; if ($?) {{ {resume} }}",
                                                    f"Set-Location -LiteralPath 'P’’; Write-Output X; ‘‘'; if ($?) {{ {resume} }}", resume]


@needs_browser
def test_щелчок_по_сессии_открывает_идущую_нет(tree, tmp_path):
    """Щелчки по «↗» строки плана и строк сессий: host.openSession получает сессию; у «●» щелчка нет."""
    data = everything(tree)
    x = next(t for t in data["tasks"] if t["t"] == "Со стопом")
    base = {"role": "выполнение", "start": "2026-10-16T08:00:00Z", "end": "2026-10-16T09:30:00Z", "at": "", "minutes": 75, "prompt": "п", "cwd": "c", "steps": []}
    x["sessions"] = [dict(base, sid="a", live=True), dict(base, sid="b", live=False)]
    x["session"], x["live_sid"] = "b", None
    other = next(t for t in data["tasks"] if t["t"] == "Стоит")           # последняя сессия плана сейчас ведёт другой план
    other["sessions"], other["session"], other["live_sid"] = [dict(base, sid="a", live=True)], "a", None
    host = ("(window.__got = [], window.__cwd = [], setTimeout(() => { const r = [...document.querySelectorAll('.r-ln')].filter(e => e.querySelector('.c3') && /Со стопом|«п»/.test(e.textContent));"
            "r.forEach(e => e.querySelector('.c11').click()); r.filter(e => e.classList.contains('kid')).forEach(e => e.click());"
            "const enter = e => e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));"
            "window.__got.push('Enter'); r.forEach(e => enter(e.querySelector('.c11'))); window.__got.push('строка'); r.forEach(enter);"
            "const d = document.createElement('pre'); d.id = 'got'; d.textContent = JSON.stringify(window.__got); const c = document.createElement('pre'); c.id = 'cwd'; c.textContent = JSON.stringify(window.__cwd); document.body.append(d, c); }, 50),"
            "Object.assign(Pult.browserHost(), { now: () => new Date(2026, 9, 16, 12, 0), getState: () => ({ xs: { 'П/2026-10-11-s': true } }), setState: () => {}, reload: null,"
            " open: () => window.__got.push('файл'), openSession: s => { window.__got.push(s.sid); window.__cwd.push(s.cwd); } }))")
    p = Page(render(data, tmp_path, host=host))
    assert json.loads(next(e for e in p.root.all(tag="pre") if e.attrs.get("id") == "got").text) == [
        "b", "b", "b", "Enter", "строка", "файл", "b"]      # ↗ плана, ↗ сессии b, строка b; Enter на «↗» строку не открывает; Enter на строках
    assert json.loads(next(e for e in p.root.all(tag="pre") if e.attrs.get("id") == "cwd").text) == ["c", "c", "c", "c"]
    stay = next(r for r in p.section("Нужно вам сейчас").all("r-ln") if r.all("c3")[0].text == "Стоит")
    assert (stay.one("c11").tag, stay.one("c11").text) == ("span", "●")


@needs_browser
def test_сигналы_внизу_критичный_поднят(tree, tmp_path):
    tree.project("П")
    tree.write("П/_Служебное/сигналы.json", json.dumps([{"текст": "авария", "уровень": "crit", "дата": "2026-10-16"},
                                                         {"текст": "мелочь", "уровень": "warn", "дата": "2026-10-16"}], ensure_ascii=False))
    p = page(tree.build(), tmp_path, "{ open: { lSig: true } }")
    assert [t for _, t, _ in p.rows("Нужно вам сейчас")] == ["авария"]
    assert {t for _, t, _ in p.rows("Сигналы автомата")} >= {"авария", "мелочь"}


@needs_browser
def test_сигнал_скрытого_проекта_не_кнопка(tree, tmp_path):
    """Кнопка выбора проекта — только у видимого проекта: сигнал сервера (его нет среди проектов) — простой текст."""
    tree.project("П")
    tree.write("_сервер.json", json.dumps({"имя": "Сервер", "замер": "2026-10-16T11:00:00", "диск": {"свободно_гб": 100},
                                           "commit": {"процент": 50}, "ожидает_перезагрузки": True,
                                           "бэкап": {"есть": True, "изменён": "2026-10-15"}}, ensure_ascii=False))
    data = tree.build(сервер={"файл": str(tree.root / "_сервер.json")})
    assert [w["text"] for w in data["server"]["why"]] == ["ждёт перезагрузки после обновлений"]
    next(x for x in data["projects"] if x["n"] == "П")["sig"] = [{"текст": "с", "уровень": "warn", "дата": "2026-10-16"}]
    sec = page(data, tmp_path, "{ open: { lSig: true } }").section("Сигналы автомата")
    got = {r.one("c2").text: len(r.all("pjb")) for r in sec.all("r-ln")}
    assert got == {"П": 1, "Сервер": 0}


@needs_browser
def test_сессия_без_плана_строкой_проекта(tree, tmp_path):
    data = build(tree, **live(tree, name="нет-такого-плана"))
    assert data["live"][0]["plan"] is None
    assert [(a, b) for a, b, _ in page(data, tmp_path).rows("Агент работает")] == [("П", "сессия без плана")]


HELPERS = r"""
require(process.argv[1]);
const { clockAt, dur, ranges, startState } = globalThis.Pult._test, now = new Date(2026, 9, 16, 12, 0);
process.stdout.write(JSON.stringify({
  clock: ['2026-10-16 18:05', '2026-10-17 09:00', '2026-10-20 09:00', '2026-10-15 23:00'].map(s => clockAt(s, now)),
  dur: [5, 59, 60, 75, 600].map(dur), ranges: [['1', '2', '3', '5а', '9'], ['4'], ['10', '9.1'], []].map(ranges),
  win: [startState({}, false).win, startState({ win: 24 }, false).win, startState({ win: 7 }, false).win] }));
"""


@pytest.mark.skipif(not NODE, reason="node не найден")
def test_подписи_времени():
    r = subprocess.run([NODE, "-e", HELPERS, str(PULT_JS)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    o = json.loads(r.stdout.decode("utf-8"))
    assert o["clock"] == ["18:05", "завтра 09:00", "20.10 09:00", "15.10 23:00"]
    assert o["dur"] == ["5 мин", "59 мин", "1 ч", "1 ч 15 мин", "10 ч"]
    assert o["ranges"] == ["1–3, 5а, 9", "4", "10, 9.1", ""]
    assert o["win"] == [6, 24, 6]


def test_в_стиле_нет_прежних_разделов():
    css = (S.HERE / "пульт.css").read_text(encoding="utf-8")
    assert not any(c in css for c in (".r-att", ".r-port", ".r-work", ".r-soon", ".pc ", ".pcs", ".lane", "button.ln", ".age-w", "svg.age", ".grow", ".filters"))


@needs_browser
@pytest.mark.parametrize("drop", [("lane", "lane_group", "forecast", "activity", "sessions"), ("lane",)], ids=["прежняя-версия", "без-полос"])
def test_данные_прежней_версии_заглушка(tree, tmp_path, drop):
    data = everything(tree)
    for t in data["tasks"]:
        for k in drop:
            t.pop(k, None)
    for k in ("queue", "pipelines", "live"):
        data.pop(k)
    data["thresholds"].pop("нужно_вам_минуты")
    p = page(data, tmp_path)
    assert "прежней версией" in p.root.one("old-data").text
    assert [s.one("t").text for s in p.root.all("sec") if s.all("sh")] == ["Проекты", "Бэклог"]


@needs_browser
def test_устаревшие_данные_прошлое_не_рисуется(tree, tmp_path):
    """Данные собраны в 12:00, страницу смотрят в 21:40: прошедших знаков и действий нет, в шапке — на какой час расчёт."""
    data = dict(everything(tree), generated="2026-10-16 12:00")
    p = page(data, tmp_path)
    (tmp_path / "ночь").mkdir()
    late = page(data, tmp_path / "ночь", at="21, 40")
    tl = late.section("Когда понадобитесь")
    assert tl.all("tl-m") == [] and tl.one("my").all("tl-s") == []
    assert "0 действий" in tl.one("my").one("tl-n").text and "расчёт на 12:00" in tl.one("sum").text and "последнее ваше" not in tl.one("sum").text
    assert "расчёт на" not in p.section("Когда понадобитесь").one("sum").text


@needs_browser
def test_за_окном_ближайшее_ваше_действие(tree, tmp_path):
    data = everything(tree)
    f = next(t for t in data["tasks"] if t["t"] == "Идёт")["forecast"]
    for i in f["items"]:
        if i["state"] == "me":
            i.update(ready="2026-10-17 10:00", a="2026-10-17 10:00", b="2026-10-17 10:10")
    f["eta_p50"], f["eta_p85"] = "2026-10-17 12:00", "2026-10-17 13:00"
    row = next(r for r in page(data, tmp_path).root.all("tl-r") if r.attrs.get("data-id") == "П/2026-10-10-p")
    assert row.one("tl-o").text == "⧗ завтра 10:00 →"


@needs_browser
def test_два_действия_с_одного_момента_один_знак(tree, tmp_path):
    data = build(tree, ("2026-10-11-s", doc("- [ ] **СТОП 1: один** Блокирован: —.", "- [ ] **СТОП 2: два** Блокирован: —.",
                                            "- [ ] **Шаг 1. А** — к. Блокирован: СТОП 1, СТОП 2.", title="Два", ждёт="СТОП 1: один; СТОП 2: два")))
    row = next(r for r in page(data, tmp_path).root.all("tl-r") if r.attrs.get("data-id") == "П/2026-10-11-s")
    marks = [m for m in row.all("tl-m") if "mine" in m.cls]
    assert len(marks) == 1 and "один" in marks[0].attrs["title"] and "два" in marks[0].attrs["title"]


@needs_browser
def test_ваше_время_как_на_шкале(tree, tmp_path):
    data = build(tree, ("2026-10-11-s", STOP))
    x = next(t for t in data["tasks"] if t["t"] == "Со стопом")
    x["minutes"] = 2
    x["forecast"]["items"][0]["p50"] = 17
    assert page(data, tmp_path).section("Нужно вам сейчас").one("r-ln").one("c6").text == "17 мин"


@needs_browser
@pytest.mark.parametrize("width", [700, 951, 1000, 1251, 1440])
def test_узкая_вкладка_задача_видна(tree, tmp_path, width):
    p = page(everything(tree), tmp_path, "{ more: { backlog: true } }", measure=True, width=width)
    heights = json.loads(next(e for e in p.root.all(tag="pre") if e.attrs.get("id") == "heights").text)
    assert [x for x in heights if x[1] not in (20, 22, 24, 26)] == []
    assert min(x[2] for x in heights if x[2]) >= 110


# ── возраст ожидания и счётчик «Нужно вам» ──────────────────────────────────────────────────────────────────────
def _row(p, title):
    return next(r for r in p.section("Нужно вам сейчас").all("row") if r.all("c3") and r.all("c3")[0].text == title)


@needs_browser
def test_ждёт_N_дней_с_пометкой(tree, tmp_path):
    tree.dirty["П"] = 0
    tree.plan_moved[("П", "2026-10-01-a.md")] = "2026-09-01"     # подменный git: дата и коммита строки «ждёт:»
    tree.plan_moved[("П", "2026-10-02-b.md")] = "2026-10-06"
    tree.plan_moved[("П", "2026-10-03-c.md")] = "2026-10-15"
    data = build(tree, ("2026-10-01-a", plan("ждёт вас", ("x", " "), title="Давно", ждёт="СТОП 1: решение")),
                 ("2026-10-02-b", plan("ждёт вас", ("x", " "), title="Неделя", ждёт="СТОП 1: решение")),
                 ("2026-10-03-c", plan("ждёт вас", ("x", " "), title="Вчера", ждёт="СТОП 1: решение")))
    p = page(data, tmp_path)
    old, week, fresh = (_row(p, t).all("c5")[0] for t in ("Давно", "Неделя", "Вчера"))   # колонка «ждёт»: дни ожидания, не движения
    assert (old.text, "crit" in old.cls) == ("45 дн.", True)
    assert (week.text, "stale" in week.cls, "crit" in week.cls) == ("10 дн.", True, False)
    assert (fresh.text, "stale" in fresh.cls, "crit" in fresh.cls) == ("1 дн.", False, False)


@needs_browser
def test_шапка_нужно_вам_и_предупреждения(tree, tmp_path):
    tree.write("П/_Служебное/Бэклог.md", backlog(("Скоро срок", "P2", "2026-10-19", "2026-10-01", "")))
    data = build(tree, ("2026-10-01-a", plan("ждёт вас", ("x", " "), title="Решить", ждёт="СТОП 1: решение")),
                 ("2026-10-02-b", plan("черновик", (" ",), title="Набросок")))
    mv = next(m for m in page(data, tmp_path).root.all("meter") if m.all("ml")[0].text.startswith("Нужно вам")).all("mv")[0]
    assert data["counts"]["attention"] == 1 and data["counts"]["warnings"] == 2
    assert mv.text.replace("\xa0", " ").startswith("1") and "предупреждений 2" in mv.text
