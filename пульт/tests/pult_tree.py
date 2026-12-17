# -*- coding: utf-8 -*-
"""Помощники тестов сборщика монитора (фикстура tree — в conftest.py): дерево тестовых проектов во временной папке.

Сборщик берётся из пульт/собрать.py этого репозитория; git подменяется функцией (словарь ответов),
поэтому дереву не нужны настоящие репозитории. Журналы сессий и папка состояния — только во временной папке
теста: настоящие ~/.claude/projects и VS Code тесты не читают.

build_compat(root, today, th, git=..., commands=...) — сборка в форме, привычной тестам: журналы и файлы состояния
задаются ключами настроек (`живые.журналы`, `сессии_планов.журналы`, `сессии_планов.файл`, `ждёт_с.файл`,
`долг.файл`), а обёртка раскладывает их в аргументы `claude_projects` и `state` сборщика.
"""
import datetime as dt
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TODAY = dt.date(2026, 10, 16)


def _load():
    spec = importlib.util.spec_from_file_location("sobrat", ROOT / "пульт" / "собрать.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


S = _load()


def block(profile="B", **extra):
    lines = [f"профиль: {profile}"] + [f"{k}: {v}" for k, v in extra.items()]
    return "# Проект\n\n## Цикл\n\n```yaml\n" + "\n".join(lines) + "\n```\n"


def plan(status="в работе", steps=("x", " "), title="Тестовый план", **fm):
    head = "\n".join([f"статус: {status}"] + [f"{k}: {v}" for k, v in fm.items()])
    body = "\n".join(f"- [{s}] **Шаг {i + 1}. Шаг** — критерий." for i, s in enumerate(steps))
    return f"---\n{head}\n---\n\n# {title}\n\n## Шаги\n{body}\n"


def backlog(*rows):
    lines = ["| Задача | Приоритет | Срок | Добавлено | Заметка |", "|---|---|---|---|---|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "# Бэклог\n\n" + "\n".join(lines) + "\n"


def _one(values, what):
    values = {str(pathlib.Path(v)) for v in values}
    if len(values) > 1:
        raise ValueError(f"тест задал {what} в разных папках: {sorted(values)}")
    return pathlib.Path(values.pop()) if values else None


def public_args(th, root):
    """Настройки теста → (настройки сборщика, claude_projects, state). Журналы — `живые.журналы`
    и `сессии_планов.журналы`; папка состояния — папка файла `сессии_планов.файл`, `ждёт_с.файл`
    или `долг.файл` (последний — только с именем долг-недели.json: другое имя в тестах значит «истории нет»)."""
    th = dict(th)
    logs, state = [], []
    live = dict(th.get("живые") or {})
    if live.get("журналы"):
        logs.append(live.pop("журналы"))
    th["живые"] = live
    sp = th.pop("сессии_планов", None) or {}
    if sp.get("журналы"):
        logs.append(sp["журналы"])
    if sp.get("файл"):
        state.append(pathlib.Path(sp["файл"]).parent)
    wc = th.pop("ждёт_с", None) or {}
    if wc.get("файл"):
        state.append(pathlib.Path(wc["файл"]).parent)
    debt = dict(th.get("долг") or {})
    f = debt.pop("файл", None)
    if f and pathlib.Path(f).name == S.DEBT_FILE:
        state.append(pathlib.Path(f).parent)
    th["долг"] = debt
    th.pop("замер", None)
    th.setdefault("vscode_storage", str(pathlib.Path(root) / "_нет-vscode"))
    return th, _one(logs, "журналы") or pathlib.Path(root) / "_нет-журналов", _one(state, "файлы состояния")


def build_compat(root, today, th, *, git=None, commands=None):
    """Сборка с подписью тестов: build(root, today, th, git=..., commands=...)."""
    th, logs, state = public_args(th, root)
    return S.build(pathlib.Path(root), th, today, git=git or S.real_git, commands=commands, claude_projects=logs, state=state)


class Tree:
    """Корень тестовых проектов: write() кладёт файл, git — ответы подменной функции git."""

    def __init__(self, root: pathlib.Path):
        self.root = root
        self.git_log = {}       # проект -> список дат коммитов за 30 дней (как --format=%cs)
        self.plan_moved = {}    # (проект, имя файла плана) -> дата последнего коммита плана
        self.subjects = {}      # проект -> [(ISO-время, тема коммита)] за 30 дней
        self.dirty = {}         # проект -> число незакоммиченных файлов; нет ключа — нет git

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def project(self, name, profile="B", **extra):
        self.write(f"{name}/CLAUDE.md", block(profile, **extra))
        return self.root / name

    def git(self, proj, *args):
        name = pathlib.Path(proj).name
        if name not in self.dirty:
            return None
        if args[:1] == ("status",):
            return "\n".join(f" M f{i}" for i in range(self.dirty[name]))
        if any(a.startswith("--format=%cI") for a in args):
            return "\n".join(f"{t}\t{s}" for t, s in self.subjects.get(name, []))
        if args[:1] == ("log",) and "--" in args:
            return self.plan_moved.get((name, pathlib.Path(args[-1]).name), "2026-10-15")
        if args[:1] == ("log",) and any(a.startswith("--since") for a in args):
            return "\n".join(self.git_log.get(name, []))
        if args[:1] == ("log",):
            dates = self.git_log.get(name, [])
            return max(dates) if dates else None
        return None

    def build(self, **th):
        return build_compat(self.root, TODAY, tree_th(**th), git=self.git, commands=self.root / "нет-общих-команд.json")


def tree_th(**th):
    """Пороги репозитория с заменами теста."""
    thresholds = json.loads((ROOT / "пульт" / "пороги.json").read_text(encoding="utf-8"))
    thresholds.update({"живые": {}, "панель_сессий": {}})      # отметки начала ответа и фон — только если тест задал
    thresholds.update(th)
    return thresholds


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def proj(data, name):
    return next(p for p in data["projects"] if p["n"] == name)


def task(data, title):
    return next(t for t in data["tasks"] if t["t"] == title)
