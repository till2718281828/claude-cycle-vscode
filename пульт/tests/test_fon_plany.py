# -*- coding: utf-8 -*-
"""Фон одной сессии у нескольких планов."""
import datetime as dt

import pytest

from pult_tree import S
import сессии_планов as SP
from stranitsa import needs_browser, page
from test_fon import agent_bg, bash_bg, note, result, use, utc, write_log
from test_prognoz import NOW, PLANS, build, doc, past


def waiting(task_id, ts, queue=True):
    """Уведомление «агент ждёт свою фоновую работу» — как в журнале 10.12: status completed, отчёта ещё нет."""
    row = note(task_id, ts, queue)
    text = (f"<task-notification>\n<task-id>{task_id}</task-id>\n<status>completed</status>\n"
            f'<summary>Agent "Ревью" is waiting on its own background work</summary>\n</task-notification>')
    if queue:
        return {**row, "content": text}
    return {**row, "message": {"role": "user", "content": text}}


# ── разбор журнала ─────────────────────────────────────────────────────────────────────────────────────────────
def test_агент_ждёт_свой_фон_не_конец(tmp_path):
    f = tmp_path / "s.jsonl"
    rows = [*agent_bg("t1", "a1", "ревью", utc(30)), waiting("a1", utc(25)), waiting("a1", utc(25), queue=False)]
    write_log(f, rows)
    assert [b["id"] for b in SP.pending_bg(f)] == ["a1"]
    write_log(f, [*rows, note("a1", utc(10))])
    assert SP.pending_bg(f) == []


def test_отчёт_с_цитатой_про_ожидание_конец(tmp_path):
    f, done = tmp_path / "s.jsonl", note("a1", utc(10))
    done["content"] = done["content"].replace("</task-notification>", "<summary>Agent finished</summary>\n<result>уведомление "
                                              "«is waiting on its own background work» — не конец</result>\n</task-notification>")
    write_log(f, [*agent_bg("t1", "a1", "ревью", utc(30)), done])
    assert SP.pending_bg(f) == []


@pytest.mark.parametrize("text, want", [
    ('pwsh -File "C:/A B/glm.ps1" -Review -Plan "C:/P/П/_Служебное/Планы/2026-10-10-p.md" -Base x', [("П", "2026-10-10-p")]),
    ('pwsh glm.ps1 -Exec -Plan _Служебное/Планы/2026-10-10-p.md -Base "задача/p"', [(None, "2026-10-10-p"), (None, "p")]),
    ('cd "C:/w/задача/П-p" && python автопроверки.py', [(None, "П-p")]),
    ("План: C:\\P\\П\\_Служебное\\Планы\\2026-10-10-p.md (критерии).\nРабота в C:\\w\\задача\\П-p (ветка задача/p).",
     [("П", "2026-10-10-p"), (None, "П-p"), (None, "p")]),
    ("python обновить.py подзадача/x", []),
    ("Ревью ветки задача/p.", [(None, "p")]),                                      # точка конца предложения
    ("задача/p: шаг 1; задача/v1.2 готова", [(None, "p"), (None, "v1.2")]),
    ("git diff задача/p...HEAD", [(None, "p")]),
    ("", []),
])
def test_планы_из_команды_и_задания(text, want):
    assert SP.named_refs(text) == want


def test_план_по_ссылкам():
    known = ["П/2026-10-10-p", "П/2026-10-11-q", "А-Б/2026-10-12-r"]
    plan = lambda refs, allowed=known: SP.named_plan(refs, known, [], allowed)      # noqa: E731
    assert plan([("П", "2026-10-10-p")]) == "П/2026-10-10-p"
    assert plan([("worktree", "2026-10-11-q")]) == "П/2026-10-11-q"                # папка worktree — не проект
    assert plan([(None, "А-Б-r")]) == "А-Б/2026-10-12-r"
    assert plan([("П", "2026-10-10-p"), (None, "q")], known[1:]) == "П/2026-10-11-q"   # закрытый план пропущен
    assert plan([(None, "нет")]) is None and plan([]) is None


def test_pending_bg_несёт_планы(tmp_path):
    f, path = tmp_path / "s.jsonl", "C:/P/П/_Служебное/Планы/2026-10-10-p.md"
    write_log(f, [use("t1", "Agent", {"description": "ревью", "prompt": f"План: {path}"}, utc(9)),
                  result("t1", {"status": "async_launched", "agentId": "a1", "description": "ревью"}, utc(9)),
                  *bash_bg("t2", "b2", "без плана", utc(5))])
    assert [(b["id"], b["plans"]) for b in SP.pending_bg(f)] == [("a1", [("П", "2026-10-10-p")]), ("b2", [])]


# ── сборка: одна сессия, несколько планов ──────────────────────────────────────────────────────────────────────
DONE = "- [x] **Шаг 1. А** — к. ⏱ 5 мин"
A, B, MAIN = "2026-10-10-a", "2026-10-11-b", "2026-10-12-main"
MAIN_STOP = doc("- [ ] **СТОП 1: решить** Блокирован: —.", "- [ ] **Шаг 2. Дальше** — к. Блокирован: СТОП 1.", status="ждёт вас",
                title="Главный", **{"ждёт": "СТОП 1: решить"})


def edit(tree, name, minutes_ago):
    return use(f"e-{name}", "Edit", {"file_path": str(tree.root / "П" / PLANS / f"{name}.md")}, utc(minutes_ago))


def agent_on(tree, name, aid, minutes_ago):
    prompt = f"Проверка.\nПлан: {tree.root / 'П' / PLANS / (name + '.md')} (критерии)"
    return [use(aid, "Agent", {"description": f"Ревью {name}", "prompt": prompt}, utc(minutes_ago)),
            result(aid, {"status": "async_launched", "agentId": aid, "description": f"Ревью {name}"}, utc(minutes_ago))]


def case(tree, bg_rows, main=MAIN_STOP, edits=((A, 60), (B, 50), (MAIN, 40)), answering=False, history=()):
    """Сессия s1 правила планы a, b (шаги отмечены) и main последним, затем запустила bg_rows."""
    logs, starts = tree.root / "журналы", tree.root / "старты"
    starts.mkdir(exist_ok=True)
    rows = [{"type": "user", "timestamp": utc(90), "cwd": str(tree.root / "П"), "message": {"role": "user", "content": "продолжай"}}]
    write_log(logs / "п" / "s1.jsonl", rows + [edit(tree, n, m) for n, m in edits] + list(bg_rows))
    for k, m in enumerate(history):
        write_log(logs / "п" / f"h{k}.jsonl", [*bash_bg(f"t{k}", f"h{k}", "раньше", utc(2000 + m)), note(f"h{k}", utc(2000))])
    if answering:
        (starts / "старт-s1.txt").write_text(f"{NOW - dt.timedelta(minutes=1):%Y-%m-%dT%H:%M:%S}\n{tree.root / 'П'}", encoding="utf-8")
    tree.write(f"П/{PLANS}/{A}.md", doc(DONE, title="План А"))
    tree.write(f"П/{PLANS}/{B}.md", doc(DONE, title="План Б"))
    data, _ = build(tree, main, past(), name=f"{MAIN}.md", скоро_понадобитесь_часов=0.1,
                    живые={"старты": str(starts), "журналы": str(logs), "часов": 2, "фон_часов": 6},
                    сессии_планов={"журналы": str(logs), "файл": str(tree.root / "указатель.json")})
    return data, {t["id"].split("/", 1)[1]: t for t in data["tasks"] if t["st"] != "бэклог"}


def test_фон_у_названного_плана_остальные_в_очереди(tree):
    """Случай 10.12: проверка плана a в фоне, b ждёт очереди, main правлен последним и ждёт вас."""
    data, x = case(tree, agent_on(tree, A, "a1", 30))
    assert (x[A]["lane"], x[A]["lane_why"]) == ("running", f"фон: Ревью {A}, с {NOW - dt.timedelta(minutes=30):%H:%M}")
    f = x[A]["forecast"]
    assert f["on_scale"] and [(i["key"], i["state"], i.get("open"), i["b"]) for i in f["items"]] == [("проверка", "bg", True, None)]
    assert x[B]["bg"] is None and x[B]["lane"] == "running" and x[B]["lane_why"].startswith("в очереди сессии, сейчас: ")
    assert x[B]["forecast"]["on_scale"] and x[B]["forecast"]["why"] == x[B]["lane_why"]
    assert not any(q["id"].endswith((A, B)) for q in data["queue"])           # проверку не просят у вас


def test_план_который_ждёт_вас_показывает_фон(tree):
    _, x = case(tree, agent_on(tree, A, "a1", 30))
    m = x[MAIN]
    assert m["lane"] == "now" and m["lane_why"] == "СТОП 1: решить"
    assert [(i["key"], i["state"]) for i in m["forecast"]["items"]][:2] == [("фон", "bg"), ("СТОП 1", "me")]


def test_срок_проверки_по_прогонам_только_у_одной_задачи(tree):
    cmd = {"command": f'python долго.py "{PLANS}/{A}.md"', "run_in_background": True}
    one = [use("t1", "Bash", cmd, utc(30)), result("t1", {"stdout": "", "backgroundTaskId": "b1"}, utc(30))]
    _, x = case(tree, one, history=(60, 60, 60))
    i = x[A]["forecast"]["items"][0]
    assert (i["state"], i["b"], i["p50"], i.get("open")) == ("bg", f"{NOW + dt.timedelta(minutes=30):%Y-%m-%d %H:%M}", 30, None)
    assert x[A]["bg"]["desc"] == "долго.py"                                  # описания нет — имя скрипта, не «команда»
    _, x = case(tree, [*one, *agent_on(tree, A, "a1", 20)], history=(60, 60, 60))
    assert x[A]["bg"]["n"] == 2 and x[A]["forecast"]["items"][0]["open"]      # у агента истории нет — конец неизвестен


def test_план_сессии_с_открытыми_шагами_ждёт_чужой_фон(tree):
    """Шаг main запустил работу по плану a: main не «запустить», а «фон»."""
    _, x = case(tree, agent_on(tree, A, "a1", 30), main=doc("- [ ] **Шаг 1. Обкатка** — к.", title="Главный"))
    assert x[MAIN]["lane"] == "running" and x[MAIN]["forecast"]["items"][0]["state"] == "bg"


def test_фон_без_плана_достаётся_плану_сессии(tree):
    _, x = case(tree, bash_bg("t1", "b1", "обновить", utc(30)))
    assert x[MAIN]["bg"]["desc"] == "обновить" and x[A]["bg"] is None and x[A]["queued"]


def test_отвечающая_сессия_фон_другого_плана(tree):
    """Сессия отвечает по main, проверка a идёт в фоне: main — «идёт», a — «фон», в панели «Сессии» — «идёт»."""
    data, x = case(tree, agent_on(tree, A, "a1", 30), main=doc("- [ ] **Шаг 1. Обкатка** — к.", title="Главный"), answering=True)
    assert x[MAIN]["bg"] is None and x[MAIN]["lane_why"] == "идёт сессия"
    assert x[A]["bg"] and x[A]["lane"] == "running"
    assert sorted((s["plan"].split("/")[1], bool(s.get("bg"))) for s in data["live"]) == [(A, True), (MAIN, False)]


@pytest.mark.parametrize("answering", [False, True])
def test_время_шага_названного_плана_от_запуска_задачи(tree, answering):
    """Сессия 90 мин вела main и 2 мин назад запустила агента по плану c: шаг c идёт 2 мин, а не «дольше обычного»."""
    c = "2026-10-13-c"
    tree.write(f"П/{PLANS}/{c}.md", doc("- [ ] **Шаг 1. Новый** — к.", title="План В"))
    talk = [{"type": "assistant", "timestamp": utc(m), "message": {"content": [{"type": "text", "text": "…"}]}} for m in range(85, 2, -5)]
    _, x = case(tree, [*talk, *agent_on(tree, c, "a1", 2)], main=doc("- [ ] **Шаг 1. Обкатка** — к.", title="Главный"), answering=answering)
    f = x[c]["forecast"]
    assert (f["step"]["elapsed"], f["step"]["over"], f["why"]) == (2, False, None)
    assert f["items"][0]["state"] == "bg" and f["items"][0]["b"]


def test_отвечающая_сессия_свой_фон_плана_который_ждёт_вас(tree):
    _, x = case(tree, agent_on(tree, MAIN, "a1", 30), answering=True)
    assert [(i["key"], i["state"]) for i in x[MAIN]["forecast"]["items"]][:2] == [("фон", "bg"), ("СТОП 1", "me")]


# ── время идущего шага плана по строкам живых сессий ──────────────
@pytest.mark.parametrize("rows, want", [
    ([{"step_minutes": 14}, {"step_minutes": 9, "bg": {"desc": "Ревью"}}], 14),      # отвечает и свой фон — время ответа
    ([{"step_minutes": 9, "bg": {"desc": "Ревью"}}], 9),                              # только фон — время с его запуска
    ([{"step_minutes": 14}, {"step_minutes": 20}], 14),                               # две отвечающие — минимум
    ([], 0),                                                                           # строк плана нет
])
def test_время_шага_плана_по_строкам_живых_сессий(rows, want):
    live = [{"plan": f"П/{MAIN}", **r} for r in rows] + [{"plan": f"П/{A}", "step_minutes": 3}]      # чужой план не мешает
    assert S.step_elapsed(live, f"П/{MAIN}") == want


def test_отвечающая_сессия_время_шага_не_по_строке_своего_фона(tree):
    """Сессия отвечает по main: шаг идёт 14 мин (13 активных минут в журнале и минута до «сейчас» после последней записи),
    свой фон main запущен 10 мин назад, последняя запись журнала 9 мин назад — время шага из строки ответа, не из строки фона."""
    last = {"type": "assistant", "timestamp": utc(9), "message": {"content": [{"type": "text", "text": "…"}]}}
    data, x = case(tree, [*agent_on(tree, MAIN, "a1", 10), last], main=doc("- [ ] **Шаг 1. Обкатка** — к.", title="Главный"),
                   edits=((A, 65), (B, 44), (MAIN, 22)), answering=True)
    assert sorted(bool(s.get("bg")) for s in data["live"] if s["plan"] == f"П/{MAIN}") == [False, True]
    assert x[MAIN]["forecast"]["step"]["elapsed"] == 14


def test_фон_дольше_всех_прогонов_не_прячет_стоп(tree):
    main = doc("- [ ] **СТОП 1: решить** Блокирован: —.", "- [ ] **Шаг 2. Б** — к. Блокирован: —.", "- [ ] **Шаг 3. В** — к. Блокирован: шаг 2.",
               title="Главный", **{"ждёт": "СТОП 1: решить"})
    _, x = case(tree, bash_bg("t1", "b1", "обновить", utc(30)), main=main, history=(5, 5, 5))
    items = {i["key"]: i for i in x[MAIN]["forecast"]["items"]}
    assert x[MAIN]["bg"]["est"]["over"] and items["шаг 2"]["open"] and items["шаг 3"]["state"] == "unknown"
    assert items["СТОП 1"]["state"] == "me" and items["СТОП 1"]["a"]


@pytest.mark.parametrize("edits, bg_ago", [(((A, 60), (B, 7 * 60), (MAIN, 40)), 30),      # b трогали раньше порога
                                           (((A, 60), (B, 50), (MAIN, 40)), 7 * 60)])     # фон старше порога — сессия не жива
def test_не_в_очереди_просит_проверку(tree, edits, bg_ago):
    _, x = case(tree, agent_on(tree, A, "a1", bg_ago), edits=edits)
    assert x[B]["queued"] is None and (x[B]["lane"], x[B]["lane_why"]) == ("now", "запустить /cycle:verify")


# ── отрисовка ──────────────────────────────────────────────────────────────────────────────────────────────────
@needs_browser
def test_шкала_фон_проверки_и_очередь(tree, tmp_path):
    data, x = case(tree, agent_on(tree, A, "a1", 30))
    tl = page(data, tmp_path).section("Когда понадобитесь")
    row = {r.attrs["data-id"].split("/", 1)[1]: r for r in tl.all("tl-r") if "data-id" in r.attrs}
    kinds = {n: [[c for c in e.cls if c != "tl-s"][0] for e in r.all("tl-s")] for n, r in row.items()}
    assert kinds[A] == ["bg"] and kinds[B] == [] and kinds[MAIN][:2] == ["bg", "me"]
    title = row[A].one("tl-s").attrs["title"]
    assert "конец неизвестен" in title and f"фон: Ревью {A}" in title and "срок по истории шагов" not in title
    assert "в очереди сессии" in row[B].text and not row[A].all("tl-t")        # подпись не поверх штриховки
