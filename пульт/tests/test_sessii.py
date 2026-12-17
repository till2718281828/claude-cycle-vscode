# -*- coding: utf-8 -*-
"""Сессия → планы по журналу."""
import json

import pytest

from pult_tree import S

Z = S.сессии_планов
A, B = r"C:\Projects\П\_Служебное\Планы\2026-10-01-a.md", r"C:\Projects\П\_Служебное\Планы\2026-10-02-b.md"
KA, KB = "П/2026-10-01-a", "П/2026-10-02-b"
KNOWN = {KA, KB, "Мой Проект/2026-10-03-c", "Мой Проект/план с пробелом", "П/дважды", "Другой/дважды"}


def tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


def prompt(text, **extra):
    return {"type": "user", "message": {"content": text}, **extra}


def scan(tmp_path, *rows, cwd=r"C:\Projects\П"):
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps({"uuid": str(i), "timestamp": f"2026-10-16T08:{i:02d}:00.000Z", "cwd": cwd, **r},
                                      ensure_ascii=False) for i, r in enumerate(rows)) + "\n", encoding="utf-8")
    return Z.scan(f, r"C:\Projects")


def roles(tmp_path, *rows, **kw):
    return {k: v["role"] for k, v in Z.plans_of(scan(tmp_path, *rows, **kw), KNOWN).items()}


EDIT_A, READ_A, READ_B = tool("Edit", file_path=A), tool("Read", file_path=A), tool("Read", file_path=B)
EXEC, VERIFY = tool("Skill", skill="cycle:execute"), tool("Skill", skill="cycle:verify")


@pytest.mark.parametrize("rows, want", [
    ([EDIT_A], {KA: "план"}),
    ([tool("Write", file_path=A)], {KA: "план"}),
    ([READ_A], {}),                                              # только читала — не в списке
    ([EXEC, READ_A], {KA: "выполнение"}),                        # начало выполнения: галочек ещё нет
    ([READ_A, EXEC], {KA: "выполнение"}),
    ([prompt("<command-name>/cycle:execute</command-name>"), READ_A], {KA: "выполнение"}),
    ([VERIFY, READ_A], {KA: "проверка"}),
    ([EXEC, EDIT_A, VERIFY], {KA: "выполнение"}),
    ([EXEC, READ_A, EDIT_A, READ_B], {KA: "выполнение"}),        # чужой план только прочитан
    ([EXEC, READ_A, READ_B], {KB: "выполнение"}),                # правок нет — последний прочитанный
    ([tool("Bash", command='cat >> "_Служебное/Планы/2026-10-01-a.md" <<EOF')], {KA: "план"}),
    ([tool("Bash", command='git add "_Служебное/Планы/2026-10-01-a.md" && git commit -m x')], {KA: "план"}),
    ([tool("Bash", command='head -5 "_Служебное/Планы/2026-10-01-a.md"')], {}),
    ([tool("Bash", command='cat "_Служебное/Планы/2026-10-01-a.md" 2>> журнал.log')], {}),
    ([{**EDIT_A, "isSidechain": True}], {}),                     # субагент
])
def test_роли(tmp_path, rows, want):
    assert roles(tmp_path, *rows) == want


@pytest.mark.parametrize("rows, want", [
    # роль — у плана, а не у сессии: execute чужого плана не делает её исполнителем этого
    ([EDIT_A, EXEC, tool("Edit", file_path=B)], {KA: "план", KB: "выполнение"}),
    ([EXEC, EDIT_A, tool("Edit", file_path=B)], {KA: "выполнение", KB: "план"}),
    ([EXEC, EDIT_A, VERIFY, tool("Edit", file_path=B)], {KA: "выполнение", KB: "проверка"}),
    ([EDIT_A, EXEC, READ_B], {KA: "план", KB: "выполнение"}),
    ([EXEC, READ_B, READ_A, EDIT_A], {KA: "выполнение"}),        # план исполнения — тот, который правят
])
def test_роль_у_каждого_плана_своя(tmp_path, rows, want):
    assert roles(tmp_path, *rows) == want


def test_план_по_пути_команды_с_cwd_чужого_проекта(tmp_path):
    rows = [tool("Bash", command='git -C /c/Projects/П add "/c/Projects/П/_Служебное/Планы/2026-10-01-a.md"')]
    assert roles(tmp_path, *rows, cwd=r"C:\Projects\Другой") == {KA: "план"}


def test_сводка_сессии(tmp_path):
    rec = scan(tmp_path, prompt("текст скилла", isMeta=True), prompt("Первый промт"), EDIT_A, prompt("второй"),
               prompt([{"type": "tool_result", "content": "x"}]))
    assert (rec["prompt"], rec["start"][11:16], rec["end"][11:16]) == ("Первый промт", "08:00", "08:04")


def test_промт_из_telegram(tmp_path):
    row = prompt('<channel source="plugin:telegram" chat_id="1">\nСделай отчёт\n</channel>', isMeta=True)
    assert scan(tmp_path, row, EDIT_A)["prompt"] == "Сделай отчёт"


@pytest.mark.parametrize("bad", [{"message": "строка"}, {"message": None}, {"timestamp": "не время"}, {"timestamp": 5}, {"cwd": 7}])
@pytest.mark.parametrize("kind", ["user", "assistant"])
def test_странная_строка_журнала(tmp_path, bad, kind):
    assert set(roles(tmp_path, {"type": kind, "message": {"content": "x"}, **bad}, EDIT_A)) == {KA}


def test_текущий_план_последний_правленный(tmp_path):
    rec = scan(tmp_path, tool("Edit", file_path=B), EDIT_A, READ_B)
    assert Z.current_plan(rec, KNOWN) == KA


def test_битые_строки_и_повтор_uuid(tmp_path):
    f = tmp_path / "s.jsonl"
    row = json.dumps({"uuid": "1", "timestamp": "2026-10-16T08:00:00Z", **EDIT_A}, ensure_ascii=False)
    f.write_text("{\n" + row + "\n" + row + "\nnull\n[]\n", encoding="utf-8")
    assert set(Z.plans_of(Z.scan(f, r"c:\projects"), KNOWN)) == {KA}


P = "_Служебное/Планы/"


@pytest.mark.parametrize("command, want", [
    # папка команды по журналу не видна: имя плана единственное на диске
    (f'cd /c/Projects/П && cat >> "{P}2026-10-01-a.md" <<EOF', {KA}),
    (f"git -C /c/Projects/П add ./{P}2026-10-01-a.md {P}2026-10-02-b.md", {KA, KB}),
    (f'git add "{P}2026-10-01-a.md" код.py && git commit -q -m "x; y"', {KA}),
    (f"git commit -m 'шаг' -- {P}2026-10-01-a.md", {KA}),
    (f"git log --grep add -- {P}2026-10-01-a.md", set()),
    (f"git diff {P}2026-10-01-a.md > вывод.txt", set()),
    (f"sed -i 's|a;b|c|' {P}2026-10-01-a.md", {KA}),
    (f"sed -n 1,5p {P}2026-10-01-a.md", set()),
    (f"cp {P}2026-10-01-a.md копия.md", set()),
    (f"cp копия.md {P}2026-10-01-a.md", {KA}),
    (f'cat >> "/c/Projects/Мой Проект/{P}2026-10-03-c.md"', {"Мой Проект/2026-10-03-c"}),
    (f'git add "{P}план с пробелом.md"', {"Мой Проект/план с пробелом"}),
    (f'python - <<EOF\np="{P}2026-10-01-a.md"\nopen(p,"w").write(s)\nEOF', {KA}),
    (f'python - <<EOF\nprint(open("{P}2026-10-01-a.md").read())\nEOF', set()),
    (f"echo it's >> {P}2026-10-01-a.md", {KA}),
    (f"git add {P}нет-такого.md", set()),
    # путь в переменной
    (f'F="{P}2026-10-01-a.md"; sed -i "s/x/y/" "$F"', {KA}),
    (f'P={P}2026-10-01-a.md\npython - "$P" <<EOF\nopen(p, "w").write(s)\nEOF', {KA}),
    (f'F={P}2026-10-01-a.md; head -3 "$F"', set()),
    # коммит с меткой плана — работа по плану, даже если файл плана правил скрипт
    ("git commit -q -m 'a: шаг 5 — сделано'", {KA}),
    ('cd x && git commit -m "a, b: общее"', {KA, KB}),
    ("git commit -m 'не слаг: правка'", set()),
])
def test_команды(tmp_path, command, want):
    assert set(roles(tmp_path, tool("Bash", command=command), cwd=r"C:\Projects\П\пульт\project")) == want


@pytest.mark.parametrize("cwd, want", [(r"C:\Projects\П\код", {"П/дважды"}), (r"C:\Projects\Другой", {"Другой/дважды"}), (r"C:\x", set())])
def test_одно_имя_в_двух_проектах(tmp_path, cwd, want):
    assert set(roles(tmp_path, tool("Bash", command=f"git add {P}дважды.md"), cwd=cwd)) == want


def test_временная_копия_не_план(tmp_path):
    assert roles(tmp_path, tool("Edit", file_path=r"C:\Home\x\AppData\Local\Temp\П\_Служебное\Планы\2026-10-01-a.md")) == {}


def test_рабочая_копия_git_тот_же_план(tmp_path):
    assert set(roles(tmp_path, tool("Edit", file_path=r"C:\Projects\П\.claude\worktrees\w1\_Служебное\Планы\2026-10-01-a.md"))) == {KA}


# ── указатель «сессия → планы» ──────────────────────────────────────────────────────────────────────────────────
class Index:
    def __init__(self, tmp_path):
        self.logs, self.file, self.root = tmp_path / "журналы", tmp_path / "сост" / "сессии-планов.json", r"C:\Projects"
        self.reads = []

    def log(self, sid, *rows, folder="c--Projects"):
        d = self.logs / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sid}.jsonl").write_text("\n".join(
            json.dumps({"uuid": f"{sid}{i}", "timestamp": f"2026-10-16T08:{i:02d}:00.000Z", "cwd": r"C:\Projects\П", **r},
                       ensure_ascii=False) for i, r in enumerate(rows)) + "\n", encoding="utf-8")

    def run(self):
        self.reads.clear()
        return Z.index(self.logs, self.file, self.root, on_scan=lambda f: self.reads.append(f.stem))


def test_указатель_читает_только_новое_и_изменённое(tmp_path):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)
    ix.log("s2", READ_A)
    first = ix.run()
    assert sorted(ix.reads) == ["s1", "s2"]
    assert ix.run() == first and ix.reads == []
    ix.log("s2", READ_A, EDIT_A)
    ix.log("s3", EDIT_A)
    assert set(ix.run()) == {"s1", "s2", "s3"} and sorted(ix.reads) == ["s2", "s3"]


def test_удалённый_журнал_уходит_из_указателя(tmp_path):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)
    ix.run()
    (ix.logs / "c--Projects" / "s1.jsonl").unlink()
    assert ix.run() == {}


def test_служебные_папки_не_читаются(tmp_path):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A, folder="C--Home-x-AppData-Local-Temp-y")
    assert ix.run() == {} and ix.reads == []


@pytest.mark.parametrize("bad", ["{", "[]", '{"версия": 0, "сессии": {"s1": {}}}'])
def test_битый_или_старый_указатель_пересобирается(tmp_path, bad):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)
    ix.file.parent.mkdir()
    ix.file.write_text(bad, encoding="utf-8")
    assert set(ix.run()) == {"s1"} and ix.reads == ["s1"]


@pytest.mark.parametrize("rows", ['[]', '{"s1": {}}', '{"s1": null}', '{"s1": {"метка": [1, 2], "запись": {}}}'])
def test_указатель_с_неверным_содержимым(tmp_path, rows):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)
    good = ix.run()
    st = (ix.logs / "c--Projects" / "s1.jsonl").stat()
    ix.file.write_text(json.dumps({"версия": Z.VERSION, "корень": ix.root, "сессии": json.loads(
        rows.replace("[1, 2]", f"[{st.st_size}, {st.st_mtime_ns}]"))}, ensure_ascii=False), encoding="utf-8")
    assert ix.run() == good


def test_указатель_занят_другой_сборкой(tmp_path, monkeypatch):
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)

    def busy(*a):
        raise PermissionError("занят")
    monkeypatch.setattr(Z.os, "replace", busy)
    assert set(ix.run()) == {"s1"}                          # разбор не теряется, записать не вышло — и ладно
    assert list(ix.file.parent.glob("*.tmp")) == []


def test_другой_корень_проектов_пересобирает(tmp_path):
    """Сборка с другим --root не должна оставить указатель, где все планы «вне папки проектов»."""
    ix = Index(tmp_path)
    ix.log("s1", EDIT_A)
    ix.root = r"C:\Другое"
    assert Z.plans_of(ix.run()["s1"], KNOWN) == {}
    ix.root = r"C:\Projects"
    assert set(Z.plans_of(ix.run()["s1"], KNOWN)) == {KA}


def test_указатель_из_файла_равен_разбору(tmp_path):
    ix = Index(tmp_path)
    ix.log("s1", prompt("Промт"), EXEC, EDIT_A)
    fresh, cached = ix.run(), ix.run()
    assert Z.plans_of(cached["s1"], KNOWN) == Z.plans_of(fresh["s1"], KNOWN) == {
        KA: {"role": "выполнение", "at": "2026-10-16T08:02:00.000Z", "days": ["2026-10-16"]}}


def test_активные_минуты_без_долгих_пауз(tmp_path):
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps({"uuid": t, "timestamp": f"2026-10-16T{t}:00Z", **EDIT_A}, ensure_ascii=False)
                           for t in ("08:00", "08:10", "09:00", "09:15")), encoding="utf-8")
    assert Z.scan(f, r"C:\Projects")["minutes"] == 25      # 10 + 15; пауза 50 мин не работа


# ── сессии и активность у плана в данных пульта ─────────────────────────────────────────────────────────────────
def build(tree, **extra):
    return tree.build(сессии_планов={"журналы": str(tree.root / "_журналы"), "файл": str(tree.root / "_сост.json")}, **extra)


def put(tree, sid, *rows, day=16, hour=8):
    d = tree.root / "_журналы" / "п"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.jsonl").write_text("\n".join(
        json.dumps({"uuid": f"{sid}{i}", "timestamp": f"2026-10-{day:02d}T{hour:02d}:{i:02d}:00.000Z", "cwd": str(tree.root / "П"), **r},
                   ensure_ascii=False) for i, r in enumerate(rows)) + "\n", encoding="utf-8")


@pytest.fixture
def plan_a(tree):
    from pult_tree import plan
    tree.project("П")
    f = tree.write("П/_Служебное/Планы/2026-10-01-a.md", plan("в работе", title="План А"))
    return tool("Edit", file_path=str(f))


def test_сессии_плана_новые_сверху_и_последняя_выполнения(tree, plan_a):
    put(tree, "s1", prompt("grill"), plan_a, day=10)
    put(tree, "s2", prompt("/execute"), EXEC, plan_a, day=12)
    put(tree, "s3", prompt("поправь решение 3"), plan_a, day=14)
    put(tree, "s4", prompt("другое"), day=15)
    x = build(tree)["tasks"][0]
    assert [(s["sid"], s["role"]) for s in x["sessions"]] == [("s3", "план"), ("s2", "выполнение"), ("s1", "план")]
    assert x["session"] == "s2"                            # ↗ — последняя сессия выполнения, а не последняя правка
    s = x["sessions"][1]
    assert (s["prompt"], s["cwd"], s["minutes"], s["live"]) == ("/execute", str(tree.root / "П"), 2, False)


def test_выполнения_не_было_ведёт_в_последнюю(tree, plan_a):
    put(tree, "s1", plan_a, day=10)
    put(tree, "s2", plan_a, day=11)
    assert build(tree)["tasks"][0]["session"] == "s2"


def test_план_без_сессий(tree, plan_a):
    x = build(tree)["tasks"][0]
    assert (x["sessions"], x["session"]) == ([], None)
    assert x["activity"] == {"commits": [0] * 30, "sessions": [0] * 30}


def test_активность_плана_по_дням(tree, plan_a):
    """Сегодня 16.10 — последний элемент; считаются коммиты «<слаг>:» своего плана и дни работы сессий."""
    tree.dirty["П"] = 0
    tree.subjects["П"] = [("2026-10-16T10:00:00+03:00", "a: шаг 1 — сделано"), ("2026-10-14T10:00:00+03:00", "a, b: общее"),
                          ("2026-10-14T10:00:00+03:00", "ab: чужой слаг"), ("2026-10-14T11:00:00+03:00", "правка a")]
    put(tree, "s1", plan_a, day=15)
    a = build(tree)["tasks"][0]["activity"]
    assert (a["commits"][-1], a["commits"][-3], sum(a["commits"])) == (1, 1, 2)
    assert (a["sessions"][-2], sum(a["sessions"])) == (1, 1)


def test_последняя_активность_плана(tree, plan_a):
    """Сессия или коммит с меткой — что позже; нет их — дата коммита файла плана; чужая метка не в счёт."""
    def active():
        return build(tree)["tasks"][0]["active"]

    def local(ts):
        return S.сессии_планов.moment(ts).astimezone().strftime("%Y-%m-%d %H:%M")
    assert active() == build(tree)["tasks"][0]["moved"]
    tree.dirty["П"] = 0
    put(tree, "s1", plan_a, day=12)
    by_session = active()
    assert by_session.startswith("2026-10-12 ")
    tree.subjects["П"] = [("2026-10-15T10:00:00+00:00", "b: чужой"), ("2026-10-11T10:00:00+00:00", "a: шаг 1")]
    assert active() == by_session
    tree.subjects["П"].append(("2026-10-14T10:00:00+00:00", "a: шаг 2"))
    assert active() == local("2026-10-14T10:00:00Z")


def test_что_сделано_по_коммитам_в_окне_сессии(tree, plan_a):
    tree.dirty["П"] = 0
    tree.subjects["П"] = [("2026-10-12T08:01:30+00:00", "a: шаг 3 — готово"), ("2026-10-12T08:01:00+00:00", "a: шаг 2 — готово"), ("2026-10-12T08:01:00+00:00", "a: СТОП 1 — добавлены шаг 9 и шаг 11"),
                          ("2026-10-13T08:00:00+00:00", "a: шаг 4 — другая сессия")]
    put(tree, "s1", EXEC, plan_a, prompt("x"), day=12)
    assert build(tree)["tasks"][0]["sessions"][0]["steps"] == ["2", "3"]


@pytest.mark.parametrize("subject, want", [
    ("a: шаг 6а — x", ["6а"]), ("a: шаги 6л, 3й и 2 — x", ["2", "3й", "6л"]), ("a: шаг 9.6м", ["9.6м"]), ("a: шаги 1–2 — x", ["1", "2"]), ("a: шаги 3, 5 и 10 — x", ["3", "5", "10"]), ("a: шаг 9.6 — x", ["9.6"]),
    ("a: шаг 3-4", ["3", "4"]), ("a: СТОП 1", []), ("a: закрыт", []),
])
def test_номера_шагов_из_темы(tree, plan_a, subject, want):
    tree.dirty["П"] = 0
    tree.subjects["П"] = [("2026-10-12T08:00:30+00:00", subject)]
    put(tree, "s1", EXEC, plan_a, day=12)
    assert build(tree)["tasks"][0]["sessions"][0]["steps"] == want


def test_сокращённый_слаг_коммита(tree):
    from pult_tree import plan
    tree.project("П")
    for n in ("2026-10-01-otchet-7-filialov", "2026-10-02-reestr-platezhey", "2026-10-03-reestr-dogovorov"):
        tree.write(f"П/_Служебное/Планы/{n}.md", plan("в работе", title=n[11:]))
    tree.dirty["П"] = 0
    tree.subjects["П"] = [("2026-10-16T10:00:00+00:00", "otchet-7: шаг 1"), ("2026-10-16T10:00:00+00:00", "reestr: шаг 1")]
    got = {t["t"]: sum(t["activity"]["commits"]) for t in build(tree)["tasks"]}
    assert got == {"otchet-7-filialov": 1, "reestr-platezhey": 0, "reestr-dogovorov": 0}     # неоднозначное не приписывается


def test_идущая_сессия_по_догадке_названа_у_плана(tree, plan_a):
    d = tree.root / "_старты"
    d.mkdir()
    (d / "старт-s9.txt").write_text(f"2026-10-16T11:55:00\n{tree.root / 'П'}", encoding="utf-8")
    x = build(tree, живые={"старты": str(d), "журналы": str(tree.root / "_журналы"), "часов": 2})["tasks"][0]
    assert (x["live"], x["live_sid"], x["sessions"]) == ("вероятно", "s9", [])


def test_указатель_негде_хранить_сессии_всё_равно_есть(tree, plan_a):
    put(tree, "s1", plan_a)
    S.index_file(tree.root).mkdir()                         # на месте файла указателя (папка состояния — tree.root) — папка
    d = build(tree)
    assert [s["sid"] for s in d["tasks"][0]["sessions"]] == ["s1"] and d["errors"] == []


def test_сбой_разбора_сессий_не_роняет_пульт(tree, plan_a, monkeypatch):
    monkeypatch.setattr(Z, "index", lambda *a, **k: 1 / 0)
    put(tree, "s1", plan_a)
    d = build(tree)
    assert d["tasks"][0]["sessions"] == [] and ["сессии планов" in e["text"] for e in d["errors"]] == [True]


def live_s9(tree):
    d = tree.root / "_старты"
    d.mkdir(exist_ok=True)
    (d / "старт-s9.txt").write_text(f"2026-10-16T11:55:00\n{tree.root / 'П'}", encoding="utf-8")
    return {"старты": str(d), "журналы": str(tree.root / "_журналы"), "часов": 2}


def test_чужая_сессия_папки_не_приписывается_плану_со_своей_сессией(tree, plan_a):
    """Случай: сессия правки монитора в другой папке (начата раньше) приписалась плану ревизии, чья сессия стояла."""
    put(tree, "s1", prompt("/execute"), EXEC, plan_a, hour=10)          # своя сессия плана работала до 10:02 UTC
    put(tree, "s9", prompt("другое"), hour=8)                           # живая сессия начата в 08:00 — раньше
    x = build(tree, живые=live_s9(tree))["tasks"][0]
    assert (x["live"], x["live_sid"]) == (None, None)


def test_сессия_после_конца_прежней_продолжает_план(tree, plan_a):
    put(tree, "s1", prompt("/execute"), EXEC, plan_a, hour=8)           # прежняя сессия плана кончилась в 08:02 UTC
    put(tree, "s9", prompt("продолжай"), hour=9)                        # новая начата позже — продолжение
    x = build(tree, живые=live_s9(tree))["tasks"][0]
    assert (x["live"], x["live_sid"]) == ("вероятно", "s9")


# ── контекст, заголовок и вид сессии для панели «Сессии» ─────────────────────────────────────────────────────────
def answer(model="claude-opus-5-5", inp=0, read=0, write=0, **extra):
    return {"type": "assistant", "message": {"model": model, "content": [{"type": "text", "text": "ок"}],
            "usage": {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
                      "output_tokens": 50}}, **extra}


def test_контекст_последнего_ответа(tmp_path):
    rec = scan(tmp_path, prompt("Начни"), answer(inp=10, read=200_000, write=5_000),
               {"type": "user", "isCompactSummary": True, "message": {"content": "сводка"}},
               answer(inp=3, read=40_000, write=2_000, model="claude-sonnet-5-5"))
    assert rec["ctx"] == {"токены": 42_003, "время": "2026-10-16T08:03:00.000Z", "модель": "claude-sonnet-5-5"}


def test_контекст_пропускает_ответ_с_нулевым_расходом(tmp_path):
    rec = scan(tmp_path, prompt("Начни"), answer(inp=5, read=1_000, write=0), answer(model="<synthetic>"))
    assert rec["ctx"]["токены"] == 1_005


def test_контекст_без_ответов_и_субагента(tmp_path):
    assert scan(tmp_path, prompt("Начни"))["ctx"] is None
    assert scan(tmp_path, prompt("Начни"), {**answer(inp=9, read=9), "isSidechain": True})["ctx"] is None


@pytest.mark.parametrize("rows, want", [
    ([prompt("Начни")], None),
    ([{"type": "ai-title", "aiTitle": "Первый"}, prompt("Начни"), {"type": "ai-title", "aiTitle": "Второй"}], "Второй"),
    ([{"type": "custom-title", "customTitle": "Моё"}, {"type": "ai-title", "aiTitle": "Авто"}], "Моё"),
    ([{"type": "custom-title", "customTitle": "Старое"}, {"type": "custom-title", "customTitle": "Новое"}], "Новое"),
])
def test_заголовок_сессии(tmp_path, rows, want):
    assert scan(tmp_path, *rows)["title"] == want


@pytest.mark.parametrize("rows, cwd, want", [
    ([prompt("Начни", entrypoint="claude-vscode")], r"C:\Projects\П", "обычная"),
    ([prompt("Начни", entrypoint="sdk-cli")], r"C:\Projects\П", "служебная"),
    ([prompt("Начни"), answer(inp=1),
      prompt('<channel source="plugin:telegram:telegram" chat_id="1">привет</channel>', isMeta=True)],
     r"C:\Projects\П", "служебная"),                              # Telegram не первым промтом
    ([prompt("Начни")], r"C:\Projects\Telegram-бот", "служебная"),
])
def test_вид_сессии(tmp_path, rows, cwd, want):
    assert scan(tmp_path, *rows, cwd=cwd)["kind"] == want


def test_указатель_с_версией_в_имени():
    from pathlib import Path
    assert Z.versioned(Path("a/сессии-планов.json")) == Path(f"a/сессии-планов.v{Z.VERSION}.json")
    assert Z.VERSION >= 10
