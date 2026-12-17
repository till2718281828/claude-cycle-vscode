# -*- coding: utf-8 -*-
"""Прогноз по оставшимся шагам плана и очередь действий пользователя.

Длительность шага — распределение из истории: оценка «⏱ ~N мин» × разброс «факт / прогноз», без оценки — факты шагов того же
исполнителя. Наблюдений меньше десяти — «мало данных», числа нет. Сумма шагов — логнормальная (Фентон — Уилкинсон): сумма медиан
занижает цепочку.

Раскладка: агенты планов работают параллельно, каждый — по одному шагу (shortcut: параллельные шаги одного плана не считаются);
пользователь один, его действия — очередью: первым то, что разблокирует больше шагов на минуту; ночью он не работает.
"""
import datetime as dt
import math
import re

MIN_BASIS = 10              # меньше наблюдений — «мало данных»
Z85 = 1.0364                # квантиль 85 % нормального распределения
STEP_LINE_RE = re.compile(r"^([ \t]*)-\s\[( |x|X)\]\s*(.*)$")
NUM = r"(?<![\w.])\d+(?:\.\d+)?[а-я]?(?!\w)"
REF_RE = re.compile(rf"([Шш]аг\w*|СТОП\w*)((?:(?:\s|,|и\b|[–-])*{NUM})*)")     # «шаги 1–2, 6а», «СТОПы 1 и 2», «СТОП»
FACT_RE = re.compile(r"⏱\s*(\d+(?:[.,]\d+)?)\s*мин(?:\s*\(прогноз\s*~?\s*(\d+(?:[.,]\d+)?))?")
ESTIMATE_RE = re.compile(r"⏱\s*~\s*(\d+)\s*мин")
WHO_RE = re.compile(r"Исполнитель:\s*(?:субагент[^\n]{0,40}?модель\s*`?(sonnet|opus|haiku|fable)\b|(sonnet|opus|haiku)\b|(субагент)|(workflow)\b)")


# ── разбор шагов ───────────────────────────────────────────────────────────────────────────────────────────────
def section(text):
    """Раздел «Шаги»; нет раздела — весь текст плана."""
    m = re.search(r"(?ms)^##\s+Шаги\s*$(.*?)(?=^##\s|\Z)", text)
    return m.group(1) if m else text


def number(s):
    return float(s.replace(",", "."))


def executor(step):
    """Исполнитель шага: «основная сессия», «workflow», «субагент» или «субагент <модель>»."""
    m = WHO_RE.search(step)
    if not m:
        return "основная сессия"
    return "workflow" if m.group(4) else ("субагент " + (m.group(1) or m.group(2) or "")).strip()


def refs(text, above, keys):
    """Ключи шагов и СТОПов, названных в тексте. «СТОП» без номера — ближайший из above, «СТОПы» — все из above."""
    out = []
    for word, nums in REF_RE.findall(text):
        kind = "СТОП" if word.startswith("СТОП") else "шаг"
        found = []
        for a, b in re.findall(rf"({NUM})(?:\s*[–-]\s*({NUM}))?", nums):
            span = range(int(a), int(b) + 1) if a.isdigit() and b.isdigit() and int(a) < int(b) < int(a) + 50 else [a]
            found += [f"{kind} {n}" for n in span]
        if not found and kind == "СТОП":
            stops = [k for k in above if k.startswith("СТОП")]
            found = stops if word == "СТОПы" else stops[-1:]
        out += [k for k in found if k in keys]
    return list(dict.fromkeys(out))


def blockers(step, above, prev, keys):
    """Что держит шаг: «Блокирован:»; поля нет или оно неясно — предыдущий шаг; «—», «нет», «/verify» — ничего."""
    m = re.search(r"Блокирован:\s*(.*?)(?:\.\s|\.$|⏱|$)", step)
    text = m.group(1).strip() if m else None
    if text is not None and re.match(r"—|-|/|нет\b|$", text):
        return []
    bare = text and re.match(rf"{NUM}", text)               # «Блокирован: 5» — номер шага без слова
    return refs(f"шаг {text}" if bare else text or "", above, keys) or prev


def step_lines(text):
    """[отступ, отмечен, текст] — строка с галочкой и её продолжение: строки с отступом; пустая строка шаг не обрывает."""
    rows, cur = [], None
    for line in section(text).splitlines():
        m = STEP_LINE_RE.match(line)
        if m:
            cur = [len(m.group(1).expandtabs()), m.group(2) != " ", m.group(3)]
            rows.append(cur)
        elif line.strip():
            if line[0] not in " \t":
                cur = None
            elif cur:
                cur[2] += " " + line.strip()
    return rows


def step_key(plain, taken):
    """(«шаг 6а» | «СТОП 2» | «СТОП» | «строка N», это СТОП) — ключ в плане единственный."""
    m = re.match(rf"(СТОП|Шаг)\s*({NUM})?", plain) or re.match(rf"()({NUM})", plain)
    stop = bool(m) and m.group(1) == "СТОП"
    key = f"{'СТОП' if stop else 'шаг'} {m.group(2)}" if m and m.group(2) else "СТОП" if stop else f"строка {len(taken)}"
    while key in taken:
        key += "'"
    return key, stop


def step_title(body):
    """Название: жирное начало шага, иначе текст до первого тире или точки."""
    bold = re.match(r"\*\*(.+?)\*\*", body)
    title = bold.group(1) if bold else re.split(r"\s+—\s+|(?<!\d)\.\s|\s*Блокирован:|\s*⏱", body.replace("**", ""))[0]
    return title.strip().rstrip(".")[:120]


def bad_mark(done, notes):
    """Пометка ⏱ есть, а числа из неё не взять: у открытого шага — «⏱ ~N мин», у отмеченного — «⏱ N мин»."""
    if "⏱" not in notes:
        return False
    est = ESTIMATE_RE.findall(notes)
    return not FACT_RE.search(notes) and not est if done else not est or int(est[-1]) < 1


def steps(text):
    """Шаги плана по порядку: key, title, stop, done, estimate, fact, planned (прогноз X у факта), who, deps, bad (битая пометка),
    parent (ключ шага, в который вложен)."""
    rows, taken = [], set()
    for indent, done, body in step_lines(text):
        body = re.sub(r"\s+", " ", body).strip()
        key, stop = step_key(body.replace("**", "").lstrip(), taken)
        taken.add(key)
        notes = re.sub(r"`[^`]*`|«[^»]*»", "", body)        # пример пометки в тексте шага — не оценка и не факт
        est, fact = ESTIMATE_RE.findall(notes), FACT_RE.findall(notes)
        parent = next((r["key"] for r in reversed(rows) if r["indent"] < indent and not r["stop"]), None) if indent else None
        rows.append({"key": key, "title": step_title(body), "stop": stop, "done": done, "indent": indent, "parent": parent,
                     "estimate": int(est[-1]) if est else None, "fact": number(fact[-1][0]) if fact else None,
                     "planned": number(fact[-1][1]) if fact and fact[-1][1] else None,
                     "who": executor(re.sub("«[^»]*»", "", body)), "body": notes, "bad": bad_mark(done, notes)})
    for i, r in enumerate(rows):
        above = [a["key"] for a in rows[:i] if a["key"] != r["parent"]]
        prev = [a["key"] for a in rows[:i] if a["parent"] == r["parent"]][-1:]      # вложенный шаг ждёт соседа, не родителя
        r["deps"] = [k for k in blockers(r.pop("body"), above, prev, taken) if k not in (r["key"], r["parent"])]
    by_key = {r["key"]: r for r in rows}
    for r in rows:
        if r["parent"]:
            r["deps"] = list(dict.fromkeys(r["deps"] + by_key[r["parent"]]["deps"]))
    return rows


# ── история ────────────────────────────────────────────────────────────────────────────────────────────────────
def groups(who):
    """Группы истории исполнителя: своя, у субагента с моделью — ещё и общая «субагент»."""
    return [who, "субагент"] if who.startswith("субагент ") else [who]


def history(all_steps):
    """{исполнитель: {facts, ratios}} по отмеченным шагам всех планов."""
    h = {}
    for s in all_steps:
        if not s["done"] or s["stop"] or not s["fact"]:
            continue
        for who in groups(s["who"]):
            g = h.setdefault(who, {"facts": [], "ratios": []})
            g["facts"].append(s["fact"])
            if s["planned"]:
                g["ratios"].append(s["fact"] / s["planned"])
    return h


def samples(step, h):
    """(распределение длительности шага в минутах или None, сколько наблюдений)."""
    n = 0
    for kind, scale in (("ratios", step["estimate"]), ("facts", 1)):
        for who in groups(step["who"]) if scale else []:
            v = h.get(who, {}).get(kind, [])
            n = max(n, len(v))
            if len(v) >= MIN_BASIS:
                return [scale * x for x in v], len(v)
    return None, n


def quantile(v, p):
    v = sorted(v)
    return v[max(0, math.ceil(p * len(v)) - 1)]


def spread(v):
    """(P50, P85) распределения, не меньше минуты."""
    a = max(1.0, quantile(v, 0.5))
    return a, max(a, quantile(v, 0.85))


def remaining(v, elapsed):
    """(P50, P85) остатка идущего шага по наблюдениям, что длиннее уже прошедшего; их меньше десяти — None."""
    longer = [x - elapsed for x in v if x > elapsed]
    return spread(longer) if len(longer) >= MIN_BASIS else None


def total(pairs):
    """(P50, P85) суммы независимых длительностей, заданных P50 и P85."""
    if not pairs:
        return 0.0, 0.0
    mean = var = 0.0
    for a, b in pairs:
        s = math.log(b / a) / Z85
        m = a * math.exp(s * s / 2)
        mean, var = mean + m, var + (math.exp(s * s) - 1) * m * m
    s2 = math.log(1 + var / mean ** 2)
    mid = mean * math.exp(-s2 / 2)
    return mid, mid * math.exp(Z85 * math.sqrt(s2))


def my_minutes(stops, kind, fallback):
    """(P50, P85, наблюдений) вашей работы на СТОПе: по виду действия, если их десять, иначе по всем СТОПам;
    истории нет — минуты вида из пороги.json. stops — [(минуты, вид)]."""
    for v in ([m for m, k in stops if k == kind], [m for m, _ in stops]):
        if len(v) >= MIN_BASIS:
            return (*spread(v), len(v))
    return float(fallback), float(fallback), 0


# ── раскладка по времени ───────────────────────────────────────────────────────────────────────────────────────
def awake(t, minutes, night):
    """Когда пользователь начнёт действие: ночь [с, до) его работу не занимает.
    shortcut: действие длиннее дня начинается утром и уходит в ночь."""
    start, end = night
    morning = t.replace(hour=end, minute=0, second=0, microsecond=0)
    evening = t.replace(hour=start, minute=0, second=0, microsecond=0)
    if t < morning:
        return morning
    if t >= evening or (t > morning and t + dt.timedelta(minutes=minutes) > evening):
        return morning + dt.timedelta(days=1)
    return t


def item(key, name, kind, p50, p85, deps=()):
    """Звено цепочки: kind «ag» — работа агента, «me» — действие пользователя; p50 None — длительность неизвестна."""
    return {"key": key, "name": name, "kind": kind, "p50": p50, "p85": p85, "deps": list(deps)}


def ready_at(r, x, now):
    """Когда сделано всё, что держит звено; None — держит ещё не разложенное."""
    left = {y["key"] for y in r["todo"]}
    return None if any(k in left for k in x["deps"]) else max([now] + [r["done"][k] for k in x["deps"] if k in r["done"]])


def place(r, x, ready, a, b, state):
    x.update(ready=ready, a=a, b=b, state=state)
    r["todo"].remove(x)
    r["out"].append(x)
    r["done"][x["key"]] = b


def run_agent(r, now):
    """Агент делает всё, что можно, по порядку плана; дошёл до шага без истории — дальше время неизвестно (stuck)."""
    while r["free"] is not None and not r["stuck"]:
        can = [(t, x) for x in r["todo"] if x["kind"] == "ag" and (t := ready_at(r, x, now)) is not None]
        if not can:
            return
        t, x = next((c for c in can if c[0] <= r["free"]), min(can, key=lambda c: c[0]))
        if x["p50"] is None:
            r["stuck"] = True
            return
        before = total(r["pairs"])[0]
        r["pairs"].append((x["p50"], x["p85"]))
        a = max(r["free"], t)
        b = a + dt.timedelta(minutes=max(1.0, total(r["pairs"])[0] - before))
        place(r, x, t, a, b, "after" if r["answered"] else "run" if len(r["pairs"]) == 1 else "auto")
        r["free"] = b


def pick_mine(can, free):
    """Следующее ваше действие: из готовых — план выше на шкале (позже активность, поле active), при равной — названное
    в `ждёт:`, затем раньше готовое; готовых нет — ближайшее по времени. Не уходит до ночи — начнётся утром (awake)."""
    waiting = sorted((c for c in can if c[0] <= free), key=lambda c: c[0])
    return max(waiting, key=lambda c: (c[1].get("active") or "", c[2].get("asked", False))) if waiting else min(can, key=lambda c: c[0])


def schedule(rows, now, night):
    """Раскладывает цепочки: у звена ready (можно начать), a, b, state (run — идёт, auto — агент сам, after — после вашего ответа,
    me); что после шага без истории, остаётся в r["todo"]. rows — [{items, live, active}]; без живой сессии агент начинает после
    первого вашего действия. Возвращает очередь ваших действий [(план, звено)]."""
    for r in rows:
        r.update(done={}, todo=list(r["items"]), out=[], free=now if r["live"] else None, pairs=[], answered=False, stuck=False)
        run_agent(r, now)
    queue, free = [], now
    while True:
        can = [(t, r, x) for r in rows for x in r["todo"] if x["kind"] == "me" and (t := ready_at(r, x, now)) is not None]
        if can:
            t, r, x = pick_mine(can, free)
            a = awake(max(free, t), x["p50"], night)
            place(r, x, t, a, a + dt.timedelta(minutes=x["p50"]), "me")
            free, r["answered"] = x["b"], True
            r["free"] = r["free"] or x["b"]
            queue.append((r, x))
            run_agent(r, now)
            continue
        r = next((r for r in rows if r["todo"] and not r["stuck"]), None)
        if r is None:
            return queue
        r["todo"][0]["deps"] = []           # shortcut: круговая зависимость — снять с первого звена, как будто её нет
        r["free"] = r["free"] or now
        run_agent(r, now)


def need(r):
    """Первое ваше действие плана: (звено, P85 готовности); из одновременных — названное в `ждёт:`; нет действий — None."""
    mine = sorted((x for x in r["out"] if x["kind"] == "me"), key=lambda x: (x["ready"], not x.get("asked", False)))
    if not mine:
        return None
    x = mine[0]
    p50, p85 = total([(y["p50"], y["p85"]) for y in r["out"] if y["kind"] == "ag" and y["b"] <= x["ready"]])
    return x, x["ready"] + dt.timedelta(minutes=p85 - p50)


def finish(r):
    """(P50, P85) момента, когда сделано всё: хвост — разброс шагов и вашей работы вместе."""
    end = max(x["b"] for x in r["out"])
    p50, p85 = total([(x["p50"], x["p85"]) for x in r["out"]])
    return end, end + dt.timedelta(minutes=p85 - p50)
