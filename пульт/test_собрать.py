# -*- coding: utf-8 -*-
"""Тесты сборщика монитора на demo/ (ожидаемое — таблица demo/README.md). Запуск: python -m pytest пульт"""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import собрать as s  # noqa: E402

DEMO = HERE.parent / "demo"


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    """Сборка демо, как её делает main: журналы сессий и базы обвязок — в папке состояния."""
    out = tmp_path_factory.mktemp("демо")
    th, logs = s.prepare_demo(DEMO, out, s.load_config(DEMO, None, demo=True))
    return s.build(DEMO, th, demo=True, claude_projects=logs, state=out)


def proj(data, name):
    return next(p for p in data["projects"] if p["n"] == name)


def task(data, title):
    return next(x for x in data["tasks"] if x["t"] == title)


def kinds(x):
    return {r["kind"] for r in x["reasons"]}


def test_demo_today_pinned(data):
    assert data["today"] == "2026-11-16"
    assert data["demo"] is True


def test_projects_and_hidden_service_files(data):
    names = [p["n"] for p in data["projects"]]
    assert names == sorted(["Бюджет 2027", "Закрытие месяца", "Казначейство", "Обучение", "Отчётность для банка",
                            "Справочники", "Учётная политика"])


def test_health_colors(data):
    assert {p["n"]: p["health"] for p in data["projects"]} == {
        "Закрытие месяца": "yellow", "Бюджет 2027": "yellow", "Казначейство": "red", "Отчётность для банка": "yellow",
        "Учётная политика": "green", "Обучение": "grey", "Справочники": "green"}


def test_reasons(data):
    z = task(data, "Закрытие октября")
    assert [r["text"] for r in z["reasons"]] == ["срок через 3 дн.", "без движения 11 дн. (порог 7)"]
    assert task(data, "Допущения бюджета")["reasons"][0]["text"] == "ждёт вас 5 дн.: согласовать курс и цену металла"
    assert task(data, "Платёжный календарь на скрипте")["reasons"][0]["text"] == "просрочено на 4 дн."
    assert task(data, "Прогноз ликвидности на 13 недель")["ready"] is True
    assert task(data, "Лимиты по банкам")["verified"] is True
    assert task(data, "Курсовые разницы")["stop"] == "СТОП: выбор метода переоценки"
    assert task(data, "Расчёт ковенантов")["reasons"][0]["text"] == "утверждён, не начат 11 дн."
    assert task(data, "Сверка с банком одним скриптом")["reasons"][0]["text"] == "в бэклоге 138 дн. — удалить?"
    assert task(data, "Пакет документов для банка")["st"] == "отложен" and task(data, "Пакет документов для банка")["due"] is None
    assert task(data, "Сценарий «цена металла −15 %»")["reasons"][0]["text"] == "срок через 4 дн."


def test_closed_plan_hidden(data):
    assert all(x["t"] != "Анкета заёмщика" for x in data["tasks"])


def test_data_errors(data):
    errs = {(e["kind"], e["p"]) for e in data["errors"]}
    assert errs == {("без шапки", "Казначейство"), ("неизвестный статус", "Казначейство"), ("срок", "Казначейство")}


def test_counts(data):
    c = data["counts"]
    # 2.1: «ждёт» — «ждёт вас», «в работе» с `ждёт:` и черновики (утвердить план): допущения бюджета, четыре плана на СТОПе
    # для каскада «Когда понадобитесь», курсовые разницы (ждут банк) и два черновика
    assert (c["overdue"], c["wait"], c["ready"], c["p1"], c["p1_limit"], c["signals"]) == (1, 8, 2, 4, 3, 2)
    assert c["no_due"] == 2          # отложенный пакет и черновик учётной политики
    assert c["backlog"] == 9
    assert [s["уровень"] for s in proj(data, "Казначейство")["sig"]] == ["crit", "warn"]


def test_signals_from_automation_subfolders(tmp_path):
    """Основной автомат и вложенные (`_Служебное/<автомат>/сигналы.json`) пишут каждый свой файл; ok и битый файл — тишина."""
    svc = tmp_path / "Оба" / "_Служебное"
    for f, text in [("сигналы.json", '[{"текст": "входящие: 2", "уровень": "warn", "дата": "2026-11-01"}]'),
                    ("Ревизия/сигналы.json", '[{"текст": "ревизия: 5 кандидатов", "уровень": "warn", "дата": "2026-11-01"}]'),
                    ("Другой/сигналы.json", '[{"текст": "всё хорошо", "уровень": "ok"}]'),
                    ("Битый/сигналы.json", "[1, 2")]:
        (svc / f).parent.mkdir(parents=True, exist_ok=True)
        (svc / f).write_text(text, encoding="utf-8")
    assert sorted(x["текст"] for x in s.signals(tmp_path / "Оба")) == ["входящие: 2", "ревизия: 5 кандидатов"]
    assert s.signals(tmp_path / "Нет") == []


def test_due_within_14_days(data):
    soon = sorted((x["due"], x["t"]) for x in data["tasks"] if x["due"] and "2026-11-16" <= x["due"] <= "2026-11-30")
    assert soon == [("2026-11-19", "Закрытие октября"), ("2026-11-20", "Лимиты по банкам"),
                    ("2026-11-20", "Сценарий «цена металла −15 %»"), ("2026-11-28", "Допущения бюджета"),
                    ("2026-11-30", "Прогноз ликвидности на 13 недель")]


def test_now_and_stage(data):
    assert proj(data, "Бюджет 2027")["now"]["kind"] == "stop"
    assert proj(data, "Бюджет 2027")["stage"]["name"] == "согласование"
    # 2.1: ведущий план — тот, где агент работает (фоновая задача платёжного календаря), а не «к проверке»
    assert proj(data, "Казначейство")["now"]["kind"] == "exec"
    assert proj(data, "Закрытие месяца")["now"]["text"] == "исполнение 2/4"
    assert proj(data, "Отчётность для банка")["now"]["kind"] == "stop"      # пояснения МСФО на СТОПе раньше старта ковенантов
    assert proj(data, "Учётная политика")["now"]["kind"] == "plan"
    assert proj(data, "Справочники")["now"]["kind"] == "quiet" and proj(data, "Справочники")["no_next"] is True
    assert proj(data, "Обучение")["cycle"] is False and proj(data, "Обучение")["personal"] is True
    assert proj(data, "Закрытие месяца")["stage"] == {"lane": "A", "name": "выгрузки", "detail": "2026-11 · 2/3"}
    assert proj(data, "Учётная политика")["stage"]["name"] == "черновик"


def test_conveyors(data):
    cs = proj(data, "Закрытие месяца")["conveyors"]
    assert [(c["period"], c["text"]) for c in cs] == [("2026-10", "закрытие"), ("2026-11", "отчёт")]


def test_activity_and_dirty(data):
    k = proj(data, "Казначейство")
    assert sum(k["activity"]["commits"]) == 14 and sum(k["activity"]["sessions"]) == 6
    assert k["dirty"] == 2 and k["commit"] == "2026-11-15"
    assert sum(proj(data, "Обучение")["activity"]["commits"]) == 0


def test_commands_and_workspaces(data):
    k = proj(data, "Казначейство")
    assert [c["id"] for c in k["commands"]] == ["calendar", "pay"] and k["commands"][1]["confirm"] is True
    assert proj(data, "Бюджет 2027")["workspace"].endswith("Бюджет 2027.code-workspace")
    assert {w["name"] for w in data["workspaces"]} == {"СтальКонструкт-Демо", "Бюджет 2027"}


def test_no_owner_blocks(data):
    assert not {"vps", "subs", "sources"} & set(data)


def session(claude, path):
    """Сессия Claude Code, как её пишет Claude Code: папка по пути, в первой записи — cwd."""
    folder = claude / s.claude_folder(path.resolve())
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{len(list(folder.iterdir()))}.jsonl"
    f.write_text('{"type":"summary"}\n' + json.dumps({"cwd": str(path.resolve())}) + "\n", encoding="utf-8")
    return dt.date.fromtimestamp(f.stat().st_mtime).isoformat()


def test_sessions_from_claude_projects(tmp_path):
    root, claude = tmp_path / "Projects", tmp_path / "claude-projects"
    for n in ("Альфа", "Альфа-плюс", "Бета", "Гамма"):
        (root / n).mkdir(parents=True)
    (root / "Альфа" / "подпапка").mkdir()
    day = session(claude, root / "Альфа" / "подпапка")   # имя папки сессий совпадает по длине с «Альфа-плюс»
    session(claude, root / "Альфа-плюс")
    session(claude, root / "Гамма")
    session(claude, root / "Гамма")
    session(claude, tmp_path / "Чужое")                    # вне папки проектов — не считаем
    sess = s.sessions_by_day(root, claude)
    assert (sess[("Альфа", day)], sess[("Альфа-плюс", day)], sess[("Бета", day)], sess[("Гамма", day)]) == (1, 1, 0, 2)
    assert sum(sess.values()) == 4


def test_user_config_overrides_defaults(tmp_path):
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"лимит_P1": 9, "личные": ["X"]}), encoding="utf-8")
    th = s.load_config(tmp_path, cfg)
    assert th["лимит_P1"] == 9 and th["личные"] == ["X"] and th["в_работе_дней"] == 7


def test_missing_config_is_error(tmp_path):
    with pytest.raises(SystemExit):
        s.load_config(tmp_path, tmp_path / "нет.json")


def test_paths_stay_inside_project(tmp_path):
    proj = tmp_path / "П"
    proj.mkdir()
    assert s.inside(proj, "_Служебное/Планы") == (proj / "_Служебное" / "Планы").resolve()
    assert s.inside(proj, "../чужое") is None


def test_bad_conveyor_is_data_error(tmp_path):
    proj = tmp_path / "П"
    (proj / "Периоды" / "2026-11").mkdir(parents=True)
    with pytest.raises(ValueError):
        s.conveyors(proj, {"этапы": [["только название"]]})
    with pytest.raises(ValueError):
        s.conveyors(proj, {"папка": "../..", "этапы": [["а", ""]]})


def test_demo_only_by_flag_or_builtin_folder(tmp_path):
    assert s.is_demo(DEMO) and s.is_demo(tmp_path, True) and not s.is_demo(tmp_path)
    (tmp_path / "Проект").mkdir()
    (tmp_path / "_активность.json").write_text('{"сегодня": "2020-01-01"}', encoding="utf-8")
    d = s.build(tmp_path, s.load_config(tmp_path, None), demo=s.is_demo(tmp_path))
    assert d["demo"] is False and d["today"] != "2020-01-01"


def test_write_outputs(tmp_path, data):
    s.write(tmp_path, data)
    assert json.loads((tmp_path / "пульт-данные.json").read_text(encoding="utf-8"))["today"] == "2026-11-16"


def test_bad_cycle_block_is_data_error_not_crash(tmp_path):
    proj = tmp_path / "А-проект"
    (proj / "Периоды").mkdir(parents=True)
    (proj / "CLAUDE.md").write_text("# А\n\n## Цикл\n\n```yaml\nпрофиль: A\nвыгрузки: Выгрузки/{период}\n"
                                    "период_файл: Периоды\n```\n", encoding="utf-8")
    d = s.build(tmp_path, s.load_config(tmp_path, None))
    assert [e["kind"] for e in d["errors"]] == ["сбой"]
    assert d["projects"][0]["stage"]["name"] == "нет периода"


def test_server_tile_on_demo(data):
    v = data["server"]
    assert (v["name"], v["disk"]["free_gb"], v["disk"]["level"], v["commit"]["pct"], v["commit"]["level"]) == ("VPS", 24.4, "ok", 87, "warn")
    assert [w["text"] for w in v["why"]] == ["commit памяти 87 %", "ждёт перезагрузки после обновлений"]
    assert v["level"] == "warn" and v["backup"]["last"] == "2026-11-15"
    assert len(v["history"]["days"]) == 30 and v["history"]["disk_free_gb"].count(None) == 2
    # 2.1: «Нужно вам» — только ваши действия (8 задач полосы «сейчас» и срочный сигнал); строки сервера — в предупреждениях.
    # Не в «сейчас»: закрытие октября (агент работает, понадобитесь после шагов), платёжный календарь (фон), курсовые разницы (банк)
    assert data["counts"]["attention"] == 8 + 1
    assert data["counts"]["warnings"] >= len(v["why"])


def test_server_tile_absent_or_broken(tmp_path):
    (tmp_path / "П").mkdir()
    assert s.build(tmp_path, s.load_config(tmp_path, None))["server"] is None
    th = {**s.load_config(tmp_path, None), "сервер": {"файл": "нет.json"}}
    assert s.build(tmp_path, th)["server"] is None
    (tmp_path / "битый.json").write_text("{", encoding="utf-8")
    d = s.build(tmp_path, {**th, "сервер": {"файл": "битый.json"}})
    assert d["server"] is None and [e["kind"] for e in d["errors"]] == ["сбой"]
    (tmp_path / "мало.json").write_text('{"диск": {}}', encoding="utf-8")
    d = s.build(tmp_path, {**th, "сервер": {"файл": "мало.json", "пороги": {"disk_warn": 50}}})
    assert d["server"] is None and d["errors"][0]["kind"] == "сбой"


def test_live_hint_without_markers(data):
    """Без папки файлов-отметок монитор пишет, что видит только фоновые задачи; с папкой (демо) — подсказки нет."""
    assert data["live_hint"] is None
    th = {**s.load_config(DEMO, None, demo=True), "живые": {"часов": 2, "фон_часов": 6}}
    hint = s.build(DEMO, th, demo=True)["live_hint"]
    assert hint and "фоновые" in hint


def test_forecast_and_debt_on_demo(data):
    """Прогноз и долг считаются на демо без ошибок: у плана без отметок ⏱ — «мало данных», не исключение."""
    assert not [e for e in data["errors"] if e["kind"] == "сбой"]
    assert "line" in data["debt"] and data["debt"]["line"].startswith("Долг:")
    whys = [x["forecast"]["why"] for x in data["tasks"] if x.get("forecast")]
    assert whys and all(w is None or w.startswith(("мало данных", "фон")) for w in whys)


def test_new_states_on_demo(data):
    """Каждое новое состояние 2.1 видно на демо (таблица demo/README.md, раздел «Монитор 2.1»)."""
    budget, rates = task(data, "Допущения бюджета"), task(data, "Курсовые разницы")
    # «ждёт вас» и «ждёт внешнего» — с возрастом от начала ожидания
    assert (budget["lane"], budget["wait_since"], budget["wait_age"]) == ("now", "2026-11-11", 5)
    assert (rates["lane"], rates["wait_since"], rates["wait_age"]) == ("external", "2026-11-12", 4)
    # идущий ответ (файл-отметка) и фоновая задача (журнал)
    live = {x["plan"]: x for x in data["live"]}
    assert set(live) == {"Закрытие месяца/2026-11-02-zakrytie-oktyabrya", "Казначейство/2026-10-28-platezhnyj-kalendar"}
    assert "bg" not in live["Закрытие месяца/2026-11-02-zakrytie-oktyabrya"]
    assert live["Казначейство/2026-10-28-platezhnyj-kalendar"]["bg"]["desc"] == "пересчёт календаря на 13 недель"
    # прогноз: с числом (история основной сессии — 14 отметок) и «мало данных» у субагента без истории
    close = task(data, "Закрытие октября")["forecast"]
    assert close["why"] is None and close["basis"] == 14 and close["eta_p50"] == "2026-11-16 12:47"
    assert task(data, "Платёжный календарь на скрипте")["forecast"]["why"] == "мало данных: субагент sonnet (0)"
    assert data["queue"] and data["queue"][0]["name"] == "запустить /cycle:verify"
    # долг: просрочка и ход за неделю по истории demo/_долг-недели.json
    d = data["debt"]
    assert (d["count"], d["overdue"], d["index"], d["added"], d["gone"]) == (4, 2, 11, 3, 1)
    assert d["line"] == "Долг: 4 · просрочен 2 · за неделю +3/−1 " + d["arrow"] and d["arrow"]
    assert [w["week"] for w in d["weeks"]][-2:] == ["2026-11-09", "2026-11-16"]
    assert not [e for e in data["errors"] if e["kind"] in ("долг", "оценка", "сбой")]


def test_cascade_on_demo(data):
    """«Когда понадобитесь» на демо — как в работе: ваши действия по многим планам идут одной очередью (каскад), время на
    СТОПе — по истории закрытых СТОПов в журналах, шаги агента разной длины."""
    q = data["queue"]
    assert len(q) == 14 and round(sum(x["p50"] for x in q)) == 216              # «14 действий · ≈3 ч 36 мин»
    for prev, nxt in zip(q, q[1:]):                                              # вы одна: следующее — не раньше конца прошлого
        assert nxt["a"] >= prev["b"]
    # чтение (26), решение (10), прочее по всем СТОПам (20) — из 22 закрытых СТОПов в журналах; запуск и закрытие — 1 мин
    assert {x["p50"] for x in q} == {1, 10, 20, 26}
    assert {(x["p50"], x["n"]) for x in q if x["n"]} == {(10, 10), (26, 11), (20, 22)}  # наблюдений: решение, чтение, все
    on = [x for x in data["tasks"] if (x.get("forecast") or {}).get("on_scale")]
    assert len(on) == 9
    firsts = sorted(x["forecast"]["items"][0]["a"] for x in on if x["forecast"]["items"] and x["forecast"]["items"][0]["a"])
    assert len(set(firsts)) >= 6                                                 # каскад: планы начинают в разное время
    agent = {i["p50"] for x in on for i in x["forecast"]["items"] if i["state"] in ("after", "auto") and i["p50"]}
    assert len(agent) >= 6 and max(agent) >= 3 * min(agent)                      # шаги разной длины


def test_sessions_panel_on_demo(data):
    """Панель «Сессии» на демо не пустая: Claude Code (идёт, фон, закончена, без плана), Codex и OpenCode."""
    p = data["_сессии_панели"]
    assert p["ошибки"] == []
    got = {(x["обвязка"], x["проект"], x["состояние"]) for x in p["сессии"]}
    assert got == {("claude", "Закрытие месяца", "идёт"), ("claude", "Казначейство", "фон"),
                   ("claude", "Бюджет 2027", "закончена"), ("claude", "Справочники", "закончена"),
                   ("codex", "Отчётность для банка", "неизвестно"), ("opencode", "Учётная политика", "закончена")}
    assert p["планы"]["Бюджет 2027/2026-11-05-dopushcheniya"]["статус"] == "ждёт вас"
    oc = next(x for x in p["сессии"] if x["обвязка"] == "opencode")
    assert oc["начало"] == "2026-11-14T10:00:00" and oc["ctx"]["токены"] == 35000


def test_demo_journals_stay_fresh(tmp_path):
    """Повторная сборка демо в ту же папку освежает время журналов: иначе через «фон_часов» фон пропал бы с демо."""
    import os
    logs = s.demo_journals(DEMO, tmp_path)
    f = next(logs.rglob("*.jsonl"))
    os.utime(f, (0, 0))
    s.demo_journals(DEMO, tmp_path)
    assert f.stat().st_mtime > 0
    assert str(DEMO.resolve()).replace("\\", "\\\\") in f.read_text(encoding="utf-8") and "{demo}" not in f.read_text(encoding="utf-8")
