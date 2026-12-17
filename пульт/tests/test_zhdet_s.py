# -*- coding: utf-8 -*-
"""Возраст ожидания плана — от коммита, который ввёл нынешнее `ждёт:`."""
import datetime as dt
import os
import subprocess

from pult_tree import S, TODAY, build_compat, plan, task, tree_th


def _repo(tmp_path):
    r = tmp_path / "П"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run(["git", "-C", str(r), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(r), "config", "user.name", "t"], check=True)
    return r


def _commit(repo, f, text, day):
    f.write_text(text, encoding="utf-8")
    env = {**os.environ, "GIT_AUTHOR_DATE": f"{day}T12:00:00", "GIT_COMMITTER_DATE": f"{day}T12:00:00"}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", day], check=True, env=env)


def _plan(wait, body="тело"):
    return plan("в работе", ("x", " "), title=body, ждёт=wait)


def test_ждёт_с_коммита_строки_а_не_последней_правки(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-06")
    _commit(repo, f, _plan("СТОП 1: решение", body="правка тела"), "2026-10-15")
    assert S.wait_since(repo, f, f.read_text(encoding="utf-8"), S.real_git, {}) == "2026-10-06"


def test_переформулировка_не_сбрасывает_возраст(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("—"), "2026-10-01")
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-06")
    _commit(repo, f, _plan("СТОП 1: утвердить связки по одной?"), "2026-10-14")
    assert S.wait_since(repo, f, f.read_text(encoding="utf-8"), S.real_git, {}) == "2026-10-06"


def test_очистка_ждёт_сбрасывает_возраст(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-02")
    _commit(repo, f, _plan(""), "2026-10-06")
    _commit(repo, f, _plan("СТОП 2: допуск"), "2026-10-14")
    assert S.wait_since(repo, f, f.read_text(encoding="utf-8"), S.real_git, {}) == "2026-10-14"


def test_без_git_даты_нет(tmp_path):
    f = tmp_path / "a.md"
    f.write_text(_plan("СТОП 1: решение"), encoding="utf-8")
    assert S.wait_since(tmp_path, f, f.read_text(encoding="utf-8"), S.real_git, {}) is None


def test_пустое_ждёт_даты_нет(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("—"), "2026-10-06")
    assert S.wait_since(repo, f, f.read_text(encoding="utf-8"), S.real_git, {}) is None


def test_повтор_берёт_кэш_без_git(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-06")
    calls, cache = [], {}
    git = lambda proj, *a: (calls.append(a), S.real_git(proj, *a))[1]
    text = f.read_text(encoding="utf-8")
    assert S.wait_since(repo, f, text, git, cache) == "2026-10-06"
    assert S.wait_since(repo, f, text, git, cache) == "2026-10-06"
    assert len(calls) == 1
    assert S.wait_since(repo, f, text + "\nещё\n", git, cache) == "2026-10-06" and len(calls) == 2   # текст другой — заново


def test_кэш_в_файле_переживает_сборку(tmp_path):
    S.save_wait_cache(tmp_path, {"x.md": {"h": "1", "d": "2026-10-06"}})
    assert (tmp_path / "ждёт-с.json").exists()
    assert S.load_wait_cache(tmp_path) == {"x.md": {"h": "1", "d": "2026-10-06"}}
    assert S.load_wait_cache(None) == {} and S.save_wait_cache(None, {"a": 1}) is None     # без папки состояния файла нет


def _x(wait_since, moved="2026-10-15"):
    return {"st": "в работе", "pr": "P2", "due": None, "moved": moved, "wait": "СТОП 1: решение",
            "wait_since": wait_since, "next": "wait"}


def test_причина_и_пометка_от_даты_ожидания():
    th = tree_th()
    x = _x("2026-10-06")
    rs = S.task_reasons(x, TODAY, th)
    assert x["wait_age"] == 10 and x["age"] == 1 and x["wait_mark"] == ">7"
    assert any(r["text"].startswith("ждёт вас 10 дн.") for r in rs)
    x = _x("2026-09-01")
    S.task_reasons(x, TODAY, th)
    assert x["wait_age"] == 45 and x["wait_mark"] == ">30"
    x = _x(None)                                # нет истории — по moved, как раньше
    S.task_reasons(x, TODAY, th)
    assert x["wait_age"] == 1 and x["wait_mark"] is None


def test_сборка_кладёт_ждёт_с_в_задачу(tree):
    tree.project("Ф")
    tree.dirty["Ф"] = 0
    tree.plan_moved[("Ф", "a.md")] = "2026-10-06"       # подменный git отвечает этой датой на log -- <файл>
    tree.write("Ф/_Служебное/Планы/a.md", plan("в работе", ("x", " "), title="Ждущий", ждёт="СТОП 1: решение"))
    x = task(tree.build(), "Ждущий")
    assert x["wait_since"] is None and x["wait_age"] == 10      # подменный git без диффа — возраст по moved


def test_ждёт_в_теле_плана_не_поле(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.md"
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-06")
    _commit(repo, f, _plan("СТОП 1: решение") + "\n" * 40 + "```\nждёт: пример поля в теле\n```\n", "2026-10-14")
    assert S.wait_since(repo, f, f.read_text(encoding="utf-8"), S.real_git, {}) == "2026-10-06"


def test_кэш_не_держит_дату_после_коммита(tmp_path):
    """Сборка до коммита (ждёт: ещё не в истории), коммит без смены текста, сборка — дата из истории, не из кэша."""
    root = tmp_path / "root"
    root.mkdir()
    repo = _repo(root)
    (repo / "CLAUDE.md").write_text("# П\n\n## Цикл\n\n```yaml\nпрофиль: B\n```\n", encoding="utf-8")
    pd = repo / "_Служебное" / "Планы"
    pd.mkdir(parents=True)
    f = pd / "a.md"
    _commit(repo, f, _plan("—"), "2026-10-01")
    f.write_text(_plan("СТОП 1: решение"), encoding="utf-8")       # не закоммичено
    th = tree_th(**{"ждёт_с": {"файл": str(tmp_path / "ждёт-с.json")}}, замер={"файл": str(tmp_path / "нет.json"), "цель": 0.5, "устарело_дней": 2},
                 долг={"файл": str(tmp_path / "нет-долга.json"), "недель": 12})
    x = task(build_compat(root, TODAY, th, git=S.real_git, commands=tmp_path / "нет.json"), "тело")
    assert x["wait_since"] is None
    _commit(repo, f, _plan("СТОП 1: решение"), "2026-10-08")
    x = task(build_compat(root, TODAY, th, git=S.real_git, commands=tmp_path / "нет.json"), "тело")
    assert x["wait_since"] == "2026-10-08" and x["wait_age"] == 8
