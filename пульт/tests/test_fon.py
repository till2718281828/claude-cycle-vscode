# -*- coding: utf-8 -*-
"""Сессия ждёт фоновую задачу: разбор журнала, полоса «Агент работает», отрезок «фон» на шкале."""
import datetime as dt
import json

import pytest

from pult_tree import S  # noqa: F401  (путь к модулям пульта)
import сессии_планов as SP
from stranitsa import needs_browser, page
from test_prognoz import NOW, PLANS, THREE, build, doc, past

PLAN = "2026-10-10-p"


def utc(minutes_ago):
    return (NOW - dt.timedelta(minutes=minutes_ago)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def use(tid, name, inp, ts):
    return {"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def result(tid, res, ts):
    return {"type": "user", "timestamp": ts, "toolUseResult": res,
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "…"}]}}


def note(task_id, ts, queue=True):
    """Уведомление о задаче: строка очереди, как в журналах Claude Code 2.1, или реплика, которая с него начинается."""
    text = f"<task-notification>\n<task-id>{task_id}</task-id>\n<status>completed</status>\n</task-notification>"
    if queue:
        return {"type": "queue-operation", "operation": "enqueue", "timestamp": ts, "content": text}
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


def stop(tid, task_id, ts, ok=True):
    """Вызов TaskStop и его результат: успешный — с toolUseResult-словарём, неудачный — is_error и строка."""
    block = {"type": "tool_result", "tool_use_id": tid, "content": "Successfully stopped" if ok else "No task found"}
    if not ok:
        block["is_error"] = True
    return [use(tid, "TaskStop", {"task_id": task_id}, ts),
            {"type": "user", "timestamp": ts, "toolUseResult": {"message": block["content"]} if ok else "Error: No task found",
             "message": {"content": [block]}}]


def bash_bg(tid, bid, desc, ts):
    return [use(tid, "Bash", {"command": "python долго.py", "description": desc, "run_in_background": True}, ts),
            result(tid, {"stdout": "", "backgroundTaskId": bid}, ts)]


def agent_bg(tid, aid, desc, ts):
    return [use(tid, "Agent", {"description": desc, "prompt": "…"}, ts),
            result(tid, {"status": "async_launched", "agentId": aid, "description": desc}, ts)]


def write_log(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")


# ── разбор журнала ─────────────────────────────────────────────────────────────────────────────────────────────
def test_задача_без_отчёта_и_с_отчётом(tmp_path):
    f = tmp_path / "s.jsonl"
    write_log(f, [*agent_bg("t1", "a1", "ревью", utc(30)), note("a1", utc(20)),
                  *bash_bg("t2", "b2", "обновить Данные", utc(15)),
                  *bash_bg("t3", "b3", "снятая", utc(10)), *stop("t4", "b3", utc(9)),
                  *agent_bg("t5", "a5", "сверка", utc(5)), *agent_bg("t6", "a6", "реплика", utc(4)), note("a6", utc(3), queue=False)])
    got = SP.pending_bg(f)
    assert [(b["id"], b["kind"], b["desc"]) for b in got] == [("b2", "команда", "обновить Данные"), ("a5", "агент", "сверка")]
    assert got[0]["since"] == utc(15)


def test_обычные_вызовы_не_фон(tmp_path):
    f = tmp_path / "s.jsonl"
    write_log(f, [use("t1", "Bash", {"command": "ls"}, utc(5)), result("t1", {"stdout": "a", "stderr": ""}, utc(5)),
                  use("t2", "Agent", {"description": "x"}, utc(4)), result("t2", {"status": "completed", "agentId": "a2"}, utc(4))])
    assert SP.pending_bg(f) == []


def test_цитата_и_неудачное_снятие_не_конец(tmp_path):
    f = tmp_path / "s.jsonl"
    quoted = {"type": "user", "timestamp": utc(3), "message": {"role": "user", "content": "смотри: <task-id>b1</task-id> в логе"}}
    write_log(f, [*bash_bg("t1", "b1", "обновить", utc(10)), quoted,
                  *bash_bg("t2", "b2", "вторая", utc(9)), *stop("t3", "b2", utc(8), ok=False)])
    assert [b["id"] for b in SP.pending_bg(f)] == ["b1", "b2"]


def monitor_bg(tid, mid, desc, ts):
    """Monitor: результат — taskId и срок, как в журналах Claude Code 2.1."""
    return [use(tid, "Monitor", {"command": "until …; do sleep 30; done", "description": desc}, ts),
            result(tid, {"taskId": mid, "timeoutMs": 1800000, "persistent": False}, ts)]


def monitor_note(mid, ts, event):
    text = f'<task-notification>\n<task-id>{mid}</task-id>\n<summary>Monitor event: "x"</summary>\n<event>{event}</event>\n</task-notification>'
    return {"type": "queue-operation", "operation": "enqueue", "timestamp": ts, "content": text}


def test_monitor_фон_до_конца_наблюдения(tmp_path):
    """Сессия ревизии 29.11 ждала Monitor — пульт считал её остановленной, план пропадал со шкалы."""
    f = tmp_path / "s.jsonl"
    write_log(f, [*monitor_bg("t1", "m1", "прогон evals", utc(30)), monitor_note("m1", utc(20), "✓ c1 (попытка 1)"),
                  *monitor_bg("t2", "m2", "истёк", utc(15)), monitor_note("m2", utc(5), "[Monitor expired after 30m with no events delivered.]"),
                  *monitor_bg("t3", "m3", "источник закончился", utc(12)), note("m3", utc(4))])
    got = SP.pending_bg(f)
    assert [(b["id"], b["kind"], b["desc"]) for b in got] == [("m1", "наблюдение", "прогон evals")]


# ── полоса и шкала ─────────────────────────────────────────────────────────────────────────────────────────────
def bg_session(tree, minutes_ago, folder="П", with_plan=True):
    """Журнал сессии без файла начала: правила план, ответ закончен, фоновая команда без отчёта."""
    logs = tree.root / "журналы"
    rows = [use("e1", "Edit", {"file_path": str(tree.root / folder / PLANS / f"{PLAN}.md")}, utc(minutes_ago + 1))] if with_plan else []
    rows[:0] = [{"type": "user", "timestamp": utc(minutes_ago + 2), "cwd": str(tree.root / folder), "message": {"role": "user", "content": "продолжай"}}]
    write_log(logs / "п" / "s1.jsonl", rows + bash_bg("t1", "b1", "обновить Данные", utc(minutes_ago)))
    (tree.root / "старты").mkdir(exist_ok=True)
    return {"живые": {"старты": str(tree.root / "старты"), "журналы": str(logs), "часов": 2, "фон_часов": 6}}


def test_план_с_фоном_в_агент_работает_и_на_шкале(tree):
    data, x = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(), **bg_session(tree, 30), скоро_понадобитесь_часов=0.1)
    assert x["lane"] == "running" and x["lane_why"] == f"фон: обновить Данные, с {(NOW - dt.timedelta(minutes=30)):%H:%M}"
    f = x["forecast"]
    assert f["on_scale"] and f["items"][0]["state"] == "bg"
    assert f["items"][0]["a"] == f"{NOW:%Y-%m-%d %H:%M}"         # от «сейчас», не от запуска: в прошлое не уходит
    assert data["live"][0]["bg"]["desc"] == "обновить Данные"


def test_фон_старше_порога_не_держит(tree):
    _, x = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(), **bg_session(tree, 7 * 60))
    assert x["lane_group"] == "start" and x.get("bg") is None


def test_без_порога_фон_не_ищется(tree):
    th = bg_session(tree, 30)
    del th["живые"]["фон_часов"]
    _, x = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(), **th)
    assert x["lane_group"] == "start"


@needs_browser
def test_отрезок_фон_в_строке_плана(tree, tmp_path):
    data, x = build(tree, doc(*THREE), past(), **bg_session(tree, 30))
    tl = page(data, tmp_path).section("Когда понадобитесь")
    row = next(r for r in tl.all("tl-r") if r.attrs.get("data-id") == x["id"])
    assert [[c for c in e.cls if c != "tl-s"][0] for e in row.all("tl-s")][:2] == ["bg", "me"]
    assert "фон: обновить Данные" in row.all("tl-s")[0].attrs["title"]
    assert tl.all("tl-k") and any("bg" in e.cls for e in tl.all("tl-k")), "в легенде шкалы нет ключа «фон»"


@needs_browser
def test_шкала_от_сейчас_с_четвертью_часа(tree, tmp_path):
    """Левый край — «сейчас» вниз до 15 мин (12:40 → 12:30), деления — на целых часах с 13."""
    data, _ = build(tree, doc(*THREE), past(), **bg_session(tree, 30))
    tl = page(data, tmp_path, at="12, 40").section("Когда понадобитесь")
    assert tl.one("nowl").attrs["style"] == f"left: {100 * 10 / 360:.2f}%;"
    assert [e.text for e in tl.all("tick-h")] == [f"{h}:00" for h in range(13, 19)]


def test_две_задачи_подпись_по_ранней(tree):
    th = bg_session(tree, 30)
    log = tree.root / "журналы" / "п" / "s1.jsonl"
    extra = "\n".join(json.dumps(r, ensure_ascii=False) for r in agent_bg("t9", "a9", "ревью", utc(10)))
    log.write_text(log.read_text(encoding="utf-8") + "\n" + extra, encoding="utf-8")
    _, x = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(), **th, скоро_понадобитесь_часов=0.1)
    assert x["lane_why"] == f"фон: обновить Данные и ещё 1, с {(NOW - dt.timedelta(minutes=30)):%H:%M}"


@needs_browser
def test_сессия_без_плана_и_данные_без_bg(tree, tmp_path):
    tree.write(f"П/{PLANS}/2026-10-11-q.md", doc("- [ ] **Шаг 1. А** — к.", title="Второй"))   # два плана в работе — план сессии не угадать
    data, _ = build(tree, doc("- [x] **Шаг 1. А** — к.", "- [ ] **Шаг 2. Б** — к."), past(),
                    **bg_session(tree, 30, with_plan=False))
    assert data["live"][0]["plan"] is None and data["live"][0]["bg"]
    (tmp_path / "a").mkdir()
    assert "фон: обновить Данные" in page(data, tmp_path / "a").section("Агент работает").text
    for s in data["live"]:
        s.pop("bg", None)
    for t in data["tasks"]:
        t.pop("bg", None)
    (tmp_path / "b").mkdir()
    lane = page(data, tmp_path / "b").section("Агент работает")      # данные прежнего сборщика: без поля bg
    assert "идёт с" in lane.text and "фон" not in lane.text
