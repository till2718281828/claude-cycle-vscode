// Монитор проектов — рендерер. Общий для вкладки «Цикл-Про» (extension.js) и браузерного пульт.html.
//
// ── Контракт данных: пульт-данные.json (пишет пульт/собрать.py, функция build), версия 2 ─────────────────────
// Причины внимания, здоровье, полосы, прогноз и счётчики считает сборщик (одна логика); рендерер их только показывает.
// «Сегодня» — поле today: на эту дату посчитаны причины. Вкладка пересобирает данные, если today не сегодняшняя
// (кроме демо: там «сегодня» закреплено); браузер показывает плашку «данные за <дата>». Относительное время
// («собрано N мин назад») — при показе.
// Данные сборщика 2.0 (без queue, live, debt, live_hint и без полей задач lane, next, forecast, bg) рисуются тоже:
// шкалы и полос нет — вместо них плашка «пересоберите», остальные разделы как есть.
//
// {
//   v: 2,
//   generated: "ГГГГ-ММ-ДД ЧЧ:ММ",          время сборки
//   today: "ГГГГ-ММ-ДД",
//   now?: "ГГГГ-ММ-ДД ЧЧ:ММ",                «сейчас» сборки — от него считан прогноз
//   demo: bool,                               папка проектов — встроенное демо
//   root: path,                               папка проектов
//   thresholds: {…пороги.json + настройки},
//   counts: { attention, warnings, overdue, wait, ready, soon, stale, signals,   «нужно вам», предупреждения и разбивка
//             work, p1, p1_limit, backlog, backlog_stale, no_due },              по причинам; шкалы шапки
//   commands: [Command],                      общие команды (пульт/команды.json) — вкладка Claude Code
//   projects: [Project],
//   tasks: [Task],
//   live?: [{ sid, p, plan: id|null, sure: bool, since, step_minutes, bg? }],   сессии, в которых сейчас идёт ответ;
//               plan null — план неизвестен (строка «сессия без плана» в полосе «Агент работает»);
//               bg: { desc, kind, n, since, script, args, est } — ответ закончен, сессия ждёт фоновую задачу без отчёта;
//               одна сессия — строка на каждый план, названный в её фоновых задачах;
//               est: { n, basis, elapsed, max, over, p50?, p85? }|null — срок по прошлым прогонам того же скрипта
//   live_hint?: string|null,                  тихая подпись в полосе «Агент работает»: как увидеть идущие ответы
//   queue?: [{ id, p, t } + Item],            ваши действия всех планов по очереди, без наложений — строка «Моя работа» шкалы
//   pipelines?: [],                           зарезервировано, всегда пусто
//   errors: [DataError],
//   workspaces: [{ name, label, path, folder, used: "ГГГГ-ММ-ДДTЧЧ:ММ"|null }],  все *.code-workspace в папке проектов
//                и папках проектов — строка «Окна»; порядок — последнее открытое окно первым, used null — в конце
//   server: Server | null                     плитка сервера (настройка «сервер»: файл состояния) — фильтры её не скрывают
//   servers?: Servers                         добавляет вкладка (модуль серверов, источники.js); нет — блока нет
//   debt?: Debt | null                        технический долг — строка индикатора в шкале «Нужно вам», не плитка;
//                                             фильтры её не скрывают
// }
// Server = { name, checked, file, thresholds: { disk_warn, disk_crit (ГБ свободно), commit_warn, commit_crit (%) },
//            disk: { free_gb, total_gb, mark, level }, ram: { free_gb, total_gb },
//            commit: { used_gb, total_gb, pct, level }, sessions: [{ user, gb }], top: [{ name, n, gb }],
//            boot, reboot_pending: bool, crashes_14d: int, backup: { last: date|null, level },
//            history: { days: [date×30], disk_free_gb: [num|null×30], commit_pct: [num|null×30] } | null,
//            level: "ok"|"warn"|"crit", why: [{ kind, text }] }   why — предупреждения в шкале «Нужно вам» и сигналы
// Servers = { checked: "ГГГГ-ММ-ДДTЧЧ:ММ:СС", list: [{ name, host, port, purpose, open: bool|null, ms: int|null }],
//             disk: { free_gb, total_gb } | null, ram: { free_gb, total_gb } | null }
// Debt = { count, overdue, overdue_high (просрочено цены «в»), index (сумма весов в/с/н = 3/2/1, просроченный ×2),
//          added, gone (за неделю против последнего снимка до текущей), arrow: "↑"|"↓"|"→"|"" (нет прошлой недели),
//          level: "ok"|"warn"|"crit" (crit — просрочен долг «в»; ok — просроченных нет и индекс не рос 2 недели),
//          line: «Долг: N · просрочен K · за неделю +a/−b ↑» — готовая строка сборщика,
//          weeks: [{ week: понедельник, index, count, overdue }] — до 12 последних, последняя — текущая,
//          projects: [{ p, count, overdue, index }] по убыванию индекса,
//          items: [{ p, t, st, price, due, event, overdue, weight, dup }] }
// TaskDebt = { price: "в"|"с"|"н", due: date, event: string, overdue: bool, weight, dup: bool (тот же долг уже в
//              плане — строка бэклога не считается) } — Task.debt, null — не долг или битая пометка;
//              Task.debt_marked — ячейка «Долг» заполнена (в том числе «—» — решено «не долг»), Task.debt_bad — пометка битая
// Command   = { id, title, prompt, confirm?: bool, hint?: string }
//             prompt — запрос, который набирается в Claude (Enter — за пользователем); confirm — спросить «Запустить?».
// Project   = { n, path, prof: "A"|"B"|"C"|null, cycle: bool, personal: bool, git: bool,
//               commit: "ГГГГ-ММ-ДД"|null,                          последний коммит
//               activity: { commits: int[30], sessions: int[30] },    по дням, последний элемент — today
//               dirty: int|null,                                     незакоммичено файлов; null — нет git
//               plans: int, backlog: int, backlog_stale: int,        открытых планов, строк бэклога, из них устаревших
//               health: "red"|"yellow"|"green"|"grey", health_why: [string],
//               no_next: bool,                                       цикл есть, нет открытых планов и бэклога
//               sig: [{ текст, уровень: "warn"|"crit", дата }],
//               files: { claude?: path, backlog?: path },
//               commands: [Command],                                 свои команды (<проект>/_Служебное/команды.json) — терминал проекта
//               stage: { lane: "A"|"B"|"C"|"—", name, detail: string|null },   этап — свой у профиля, считается сам:
//                      A — «выгрузки» (не все на месте) | «расчёт» | «нет периода», detail «2026-08 · 6/7»;
//                      B — «разработка» (есть открытые планы) | «сопровождение» (планов нет, активность есть) | «пауза»;
//                      C — по ведущему плану: «черновик» | «в работе» | «согласование» (ждёт вас) | «готово» (планов нет);
//                      без цикла («—») — «активен» | «спит» (нет коммитов и сессий 30 дней)
//               now: { kind: "stop"|"admit"|"ready"|"exec"|"start"|"plan"|"quiet", text, task: id|null } }
//                      что идёт сейчас — ведущий план: план с живой сессией, затем стоп (статус «ждёт вас»; «в работе» со СТОПом
//                      в `ждёт:` — exec, план идёт), допуск, к проверке или к закрытию (kind ready), исполнение k/n, к старту,
//                      план; иначе «тихо»
//               phase: { i: 0..3, stop: bool, text, task, also_stop? } | null      фаза схемы «Цикл работы» по ведущему плану:
//                      0 план (черновик) · 1 исполнение (утверждён, в работе, ждёт вас) · 2 проверка (next verify)
//                      · 3 закрытие (next close или admit); stop — «Сейчас» стоп или допуск
//                      also_stop — сколько ещё планов проекта на стопе или допуске, кроме ведущего (нет поля — 0)
//               conveyors: [{ period, steps: [string], done: [bool], cur: int, text, detail }]   конвейеры периодов
//                      (открытых может быть несколько — строки в раскрытом проекте); этапы — из настройки «конвейеры»;
//                      cur = числу этапов — период закрыт
//               workspace: path|null                                 свой .code-workspace проекта
//             Здоровье: red — просрочка или crit-сигнал; yellow — «ждёт вас» (или «в работе» со СТОПом) сверх порога,
//             план без движения, срок скоро, warn-сигнал; grey — нет коммитов и сессий 30 дней; иначе green. Бэклог
//             на здоровье не влияет (у него своя шкала устаревания).
// Task      = { id, p, t, st, pr: "P1"|"P2"|"P3", due: date|null, moved: date|null,
//               step: [k, n]|null,                                   отмечено шагов из всех
//               stop: string|null,                                   ближайший неотмеченный шаг — СТОП: его текст
//               ready: bool,                                         все шаги отмечены
//               verified: bool,                                      в «Отклонениях» есть запись прогона /verify
//               next: "verify"|"close"|"admit"|"wait"|null,         что дальше с планом: verify — шаги отмечены;
//                      close — и verify прошёл; admit — ждёт допуска к выдаче; wait — «ждёт вас» или «в работе»
//                      с другим непустым `ждёт:` («—» и «-» — пусто; СТОП не держит план), даже при всех отмеченных
//                      шагах. Состояние брать отсюда; нет поля (данные 2.0) — из ready/verified/статуса
//               wait: string|null, file: path|null, note?: string, debt: TaskDebt|null,
//               age: int|null, limit: int|null,                      дней без движения и порог для статуса
//               wait_since: date|null, wait_age: int|null, wait_mark: ">N"|null,   с какого дня и сколько дней план ждёт
//                                                                    вас; wait_mark — превышена пометка «ждёт_пометки_дней»
//               reasons: [{ kind: "crit"|"wait"|"ready"|"warn"|"stale", text }],
//               action: string|null, atype: string|null, minutes: int|null, unblock: int|null, score: число|null }
//             st: черновик | утверждён | в работе | ждёт вас | отложен | бэклог.
//             Порядок строк полос — по score (разблокируемых шагов на минуту вашего действия), при равенстве —
//             приоритет и срок; задачи без действия (score null) — в конце. action — ваше действие одной фразой
//             (текст `ждёт:`, СТОП, «утвердить план», «запустить /cycle:verify» у next verify, «закрыть: /cycle:close-task»
//             у next close), atype — его тип, minutes — цена по порогам «нужно_вам_минуты», unblock — шагов
//             (у готового плана и строки бэклога — 1). stale — в «Бэклоге» (устаревшие) и в шкале «Задачи».
// Полосы — ещё поля Task, у строк бэклога только lane, lane_group, lane_why:
//               lane: "now"|"soon"|"running"|"external"|"parked"|null, lane_group (у now): "check"|"decide"|"start"|"backlog"|null,
//               lane_why: string|null, live: "уверенно"|"вероятно"|null,
//               sessions: [{ sid, role: "план"|"выполнение"|"проверка", start, end, at (ISO, UTC), minutes, prompt, cwd, steps: [string], live }],
//               session: sid последней сессии выполнения|null, live_sid: sid идущей|null, bg: как у live|null,
//               queued: string|null — подпись плана в очереди живой сессии, activity: { commits: int[30], sessions: int[30] },
//               active: "ГГГГ-ММ-ДД[ ЧЧ:ММ]"|null (последняя активность — порядок строк шкалы),
//               forecast: Forecast|null (нет у бэклога, «внешнего» и отложенных)
// Forecast  = { why: "мало данных: …"|null, basis: int|null (наблюдений), step: { key, elapsed, p50, over }|null (идущий шаг, мин),
//               on_scale: bool, steps, stops (сколько осталось работы агента и ваших действий), minutes_p50, minutes_p85 (работа агента),
//               mine (ваших минут), end: чем кончится, eta_p50, eta_p85: "ГГГГ-ММ-ДД ЧЧ:ММ"|null, need: { at, p85, text }|null, items: [Item] }
// Item      = { key, name, state: "run"|"bg"|"auto"|"after"|"me"|"unknown", p50, n, ready, a, b, open? }
//             open — у bg без конца (b null); unknown — времени нет: до него шаг без истории
// DataError = { kind: "без шапки"|"неизвестный статус"|"срок"|"команда"|"сбой"|"долг"|…, p, file, text }
//             «сбой» — сборщик не смог разобрать файл проекта; остальной монитор собран.
// Команды — пульт/команды.json (общие) и <проект>/_Служебное/команды.json (свои):
//   [{ "id", "название", "запрос", "подтвердить"?: bool, "подсказка"? }] → Command; без id или запроса — ошибка данных.

(function (global) {
  'use strict';

  // ── DOM без innerHTML: данные — тексты из файлов проектов ───────────────────────────────────────────────────
  const SVGNS = 'http://www.w3.org/2000/svg';
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k === 'style') e.style.cssText = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat(Infinity)) if (c != null && c !== false) e.append(c instanceof Node ? c : String(c));
    return e;
  }
  function sv(tag, attrs, ...kids) {
    const e = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, v);
    for (const c of kids.flat()) if (c != null) e.append(c instanceof Node ? c : String(c));
    return e;
  }
  const PATHS = {
    crit: 'M8 4.6v4.1M8 10.8v.5', wait: 'M6.4 5.6v4.8M9.6 5.6v4.8', ready: 'M5.1 8.2l2 2 3.9-4.1',
    warn: 'M8 4.9V8l2.1 1.3', stale: 'M5.3 8h5.4', none: '',
    sig: 'M4 11.2h8l-1.1-1.5V7.1a2.9 2.9 0 0 0-5.8 0v2.6zM6.9 12.9h2.2',
    run: 'M5.2 3.6v8.8l6.9-4.4z', copy: 'M5.5 5.5h6.5v8h-6.5zM3.5 10.5v-7.5h6.5',
    refresh: 'M12.8 8a4.8 4.8 0 1 1-1.4-3.4M12.9 2.6v2.7h-2.7', chev: 'M4 6l4 4 4-4',
    file: 'M3.8 2.5h5.6l2.8 2.8v8.2H3.8zM9.4 2.5v2.8h2.8', term: 'M3 4.6L6.5 8 3 11.4M8 12h5',
    win: 'M2.5 3.5h11v9h-11zM2.5 6h11',
  };
  function icon(name) {
    const ring = ['crit', 'wait', 'ready', 'warn', 'stale', 'none'].includes(name);
    return sv('svg', { viewBox: '0 0 16 16', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5',
      'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
      ring ? sv('circle', { cx: 8, cy: 8, r: 6.3 }) : null,
      PATHS[name] ? sv('path', { d: PATHS[name], fill: name === 'run' ? 'currentColor' : 'none' }) : null);
  }

  // ── даты и подписи ─────────────────────────────────────────────────────────────────────────────────────────
  const D = s => { const [y, m, d] = String(s).slice(0, 10).split('-').map(Number); return new Date(y, m - 1, d); };
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const dm = s => { const d = D(s); return `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}`; };
  const WD = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
  const days = (a, b) => Math.round((D(b) - D(a)) / 86400000);
  const plural = (n, a, b, c) => { const m = Math.abs(n) % 100, k = m % 10; return m > 10 && m < 20 ? c : k === 1 ? a : k >= 2 && k <= 4 ? b : c; };
  function ago(generated, now) {
    const [d, t = '00:00'] = String(generated).split(' ');
    const g = D(d); const [hh, mm] = t.split(':').map(Number); g.setHours(hh, mm);
    const min = Math.max(0, Math.round((now - g) / 60000));
    if (min < 1) return 'только что';
    if (min < 60) return `${min} мин назад`;
    const hrs = Math.round(min / 60);
    if (hrs < 24) return `${hrs} ч назад`;
    const dd = Math.round(hrs / 24); return `${dd} ${plural(dd, 'день', 'дня', 'дней')} назад`;
  }

  const hm = d => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  const hhmm = s => String(s || '').slice(11, 16);      // «ЧЧ:ММ» из «ГГГГ-ММ-ДД ЧЧ:ММ»; нет времени — пусто
  // момент словами: сегодня — «18:39», завтра — «завтра 10:30», дальше — «26.11 10:30»
  function clockAt(when, now) {
    const d = when instanceof Date ? when : new Date(String(when).replace(' ', 'T')), n = days(iso(now), iso(d));
    return (n === 0 ? '' : n === 1 ? 'завтра ' : dm(iso(d)) + ' ') + hm(d);
  }
  const dur = m => m < 60 ? `${Math.round(m)} мин` : `${Math.floor(m / 60)} ч${Math.round(m % 60) ? ` ${Math.round(m % 60)} мин` : ''}`;
  // ['1','2','3','5а','9'] → «1–3, 5а, 9»
  function ranges(keys) {
    const out = [];
    for (const k of keys) {
      const g = out[out.length - 1], n = /^\d+$/.test(k) ? Number(k) : null;
      if (g && n !== null && g.b === n - 1) g.b = n; else out.push({ a: k, b: n === null ? k : n });
    }
    return out.map(g => String(g.a) === String(g.b) ? g.a : `${g.a}–${g.b}`).join(', ');
  }

  const ORDER = { crit: 0, wait: 1, ready: 2, warn: 3, stale: 4 };
  const ATT = ['crit', 'wait', 'ready', 'warn'];
  const COLOR = { crit: 'red', wait: 'blue', ready: 'green', warn: 'yellow', sig: 'purple', stale: 'orange' };
  const HEALTH = { red: 0, yellow: 1, green: 2, grey: 3 };
  const HEALTH_TXT = { red: 'просрочка или срочный сигнал', yellow: 'ждёт, стоит или срок скоро', green: 'идёт', grey: 'нет активности 30 дней' };
  const ACTIVE = new Set(['в работе', 'ждёт вас', 'утверждён']);
  // `ждёт:` пустое или прочерк («ждёт: —» в настоящих планах) — «ничего не ждёт»; сборщик отдаёт такое как null
  const hasWait = x => !!x.wait && !['', '—', '-'].includes(String(x.wait).trim());
  const primary = x => x.reasons.filter(r => r.kind !== 'stale').sort((a, b) => ORDER[a.kind] - ORDER[b.kind])[0];
  const prRank = p => ({ P1: 1, P2: 2, P3: 3 }[p] || 9);
  const sumAct = p => p.activity.commits.reduce((a, b) => a + b, 0) + p.activity.sessions.reduce((a, b) => a + b, 0);

  function relPath(file, base) {
    if (!file) return '';
    const f = file.toLowerCase(), b = base ? base.toLowerCase() : '';
    return b && (f.startsWith(b + '\\') || f.startsWith(b + '/')) ? file.slice(base.length + 1) : file;
  }
  // Что дальше с планом — поле next сборщика; в данных 2.0 его нет — по ready/verified и статусу, как считал 2.0.
  const nextKey = x => x.next !== undefined ? x.next
    : x.ready ? (x.verified ? 'close' : 'verify') : x.st === 'ждёт вас' ? 'wait' : null;
  // Команда по задаче: что делать дальше с планом. Запуск — в папке проекта. task — id задачи: по нему
  // вкладка VS Code строит команду заново из данных (команды.js), запрос из webview не исполняется.
  function taskCmd(x, proj) {
    if (x.st === 'бэклог' || !x.file) return null;
    const rel = relPath(x.file, proj && proj.path), nx = nextKey(x);
    if (nx === 'close' || nx === 'admit') return { id: 'close', title: 'Закрыть: /cycle:close-task', prompt: '/cycle:close-task ' + rel, task: x.id };
    if (nx === 'verify') return { id: 'verify', title: 'Проверить: /cycle:verify', prompt: '/cycle:verify ' + rel, task: x.id };
    if (x.st === 'черновик') return { id: 'plan', title: 'План: /cycle:plan-task', prompt: '/cycle:plan-task ' + rel, task: x.id };
    return { id: 'execute', title: 'Продолжить: /cycle:execute', prompt: '/cycle:execute ' + rel, task: x.id };
  }

  // ── мелкие элементы ────────────────────────────────────────────────────────────────────────────────────────
  const dot = (cls, title) => h('span', { class: 'dot ' + cls, title, role: 'img', 'aria-label': title });
  const chip = (cls, text, title) => h('span', { class: 'chip ' + cls, text, title });
  const prB = p => h('span', { class: 'pr ' + p, text: p, title: 'приоритет ' + p });
  function stack(parts, total) {
    const used = parts.reduce((a, p) => a + p.n, 0);
    return h('div', { class: 'stack', role: 'img', 'aria-label': parts.map(p => `${p.label}: ${p.n}`).join(', ') },
      parts.filter(p => p.n > 0).map(p => h('i', { class: p.cls, style: `flex:${p.n} 1 0`, title: `${p.label}: ${p.n}` })),
      total && total > used ? h('i', { class: 'rest', style: `flex:${total - used} 1 0` }) : null);
  }
  function progress(x) {
    if (!x.step || !x.step[1]) return h('span', { class: 'prog-w', text: '—' });
    const [k, n] = x.step, pct = (100 * k / n).toFixed(1);
    return h('span', { class: 'prog-w', title: `отмечено шагов ${k} из ${n}` + (x.stop ? `; следующий — ${x.stop}` : '') },
      h('span', { class: 'track' }, h('span', { class: 'fill', style: `width:${pct}%` + (nextIc(x) === 'ready' ? ';background:var(--p-green)' : '') }),
        x.stop ? h('span', { class: 'stop', style: `left:${pct}%`, title: x.stop }) : null),
      h('span', { class: 'num', text: `${k}/${n}` }));
  }
  // Лента фаз: done — пройдены, i — текущая; stop — ромб «ждёт вашего ок» на текущей.
  const PHASES = ['план', 'исполнение', 'проверка', 'закрытие'];
  function strip(labels, i, opts) {
    opts = opts || {};
    return h('span', { class: 'strip', role: 'img', 'aria-label': labels.map((l, k) => (k === i ? '▶ ' : '') + l).join(' · '),
      title: labels.map((l, k) => (k < i || (opts.done && opts.done[k]) ? '✓ ' : k === i ? '▶ ' : '· ') + l).join('\n') },
      labels.map((l, k) => h('i', { class: (opts.small ? 's ' : '') + (k < i || (opts.done && opts.done[k] && k !== i) ? 'd' : k === i ? 'c' + (opts.ready ? ' ok' : '') : '') },
        k === i && opts.stop ? h('b') : null)));
  }

  // шкала активности общая для всех строк; редкие пики выше 98-го перцентиля упираются в потолок
  function actMax(projects) {
    const all = projects.flatMap(p => p.activity.commits.map((c, i) => c + p.activity.sessions[i])).filter(v => v > 0).sort((a, b) => a - b);
    return Math.max(4, all.length ? all[Math.max(0, Math.floor(all.length * 0.98) - 1)] : 4);
  }
  function activity(p, max, w) {
    w = w || 96;
    const c = p.activity.commits, s = p.activity.sessions, n = c.length, gap = 0.8, bw = (w - gap * (n - 1)) / n;
    const svg = sv('svg', { class: 'act', viewBox: `0 0 ${w} 16`, preserveAspectRatio: 'none', role: 'img', style: `width:${w}px`,
      'aria-label': `активность за ${n} дней: коммитов ${c.reduce((a, b) => a + b, 0)}, сессий ${s.reduce((a, b) => a + b, 0)}` },
      sv('line', { x1: 0, x2: w, y1: 15.5, y2: 15.5, stroke: 'var(--p-line)', 'stroke-width': 1 }));
    for (let i = 0; i < n; i++) {
      const v = c[i] + s[i]; if (!v) continue;
      const bh = Math.max(1.5, 15 * Math.min(v, max) / max);
      svg.append(sv('rect', { x: (i * (bw + gap)).toFixed(2), y: (15 - bh).toFixed(2), width: bw.toFixed(2), height: bh.toFixed(2),
        rx: 0.6, fill: 'var(--p-blue)' }, sv('title', {}, `${n - 1 - i ? `${n - 1 - i} дн. назад` : 'сегодня'}: коммитов ${c[i]}, сессий ${s[i]}${v > max ? ' (выше шкалы)' : ''}`)));
    }
    return svg;
  }

  // Плитка сервера: диск и commit полосами с порогами, тренды, кто ест память, аптайм, сбои, бэкап.
  const gb = v => String(v).replace('.', ',');
  function srvBar(value, max, ticks, level, title) {
    return h('span', { class: 'track', title },
      h('span', { class: 'fill' + (level === 'crit' ? ' over' : level === 'warn' ? ' stale' : ''), style: `width:${Math.min(100, 100 * value / max).toFixed(1)}%` }),
      ticks.map(t => h('span', { class: 'tick', style: `left:${(100 * t / max).toFixed(1)}%` })));
  }
  function spark(vals, lo, hi, days) {
    const have = (vals || []).filter(v => v != null).length;
    if (!have) return h('span', { class: 'muted spk0', text: 'тренд позже', title: 'тренд за 30 дней появится с историей в файле состояния сервера' });
    // пара точек у правого края читается как черта — пока истории меньше трёх дней, пишем, с какого дня она есть
    if (have < 3) {
      const first = days && days[vals.findIndex(v => v != null)];
      return h('span', { class: 'muted spk0', text: first ? `тренд с ${dm(first)}` : 'тренд позже', title: 'тренд за 30 дней копится по замерам в файле состояния сервера' });
    }
    const w = 90, n = vals.length, pts = vals.map((v, i) => v == null ? null : [i * w / (n - 1), 15 - 14 * (v - lo) / Math.max(1e-9, hi - lo)]);
    const d = pts.reduce((a, q, i) => q ? a + (a && pts[i - 1] ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1) : a, '');
    return sv('svg', { class: 'spk', viewBox: `0 0 ${w} 16`, preserveAspectRatio: 'none' }, sv('path', { d, fill: 'none', stroke: 'var(--p-blue)', 'stroke-width': 1.5 }));
  }
  // Обязательны только диск.свободно_гб и commit.процент (README): чего нет в файле — того нет и на плитке.
  function serverTile(v, now) {
    const T = v.thresholds, num = x => typeof x === 'number' && isFinite(x);
    const boot = v.boot && v.checked ? new Date(v.checked) - new Date(v.boot) : NaN;
    const upd = num(boot) && boot >= 0 ? Math.round(boot / 86400000 * 10) / 10 : null;   // аптайм на момент замера
    const min = v.checked ? Math.round((now - new Date(v.checked)) / 60000) : NaN;
    const dt = v.disk.total_gb, used = num(dt) ? dt - v.disk.free_gb : null;
    const memTxt = num(v.commit.used_gb) && num(v.commit.total_gb) ? ` · ${gb(v.commit.used_gb)}/${gb(v.commit.total_gb)}` : '';
    const rt = num(v.ram.total_gb) ? v.ram.total_gb : null;
    const top = (v.top || []).filter(x => num(x.gb)).slice(0, 3);
    return h('div', { class: 'meter srv lv-' + v.level, title: v.file },
      h('div', { class: 'ml' }, h('span', {}, dot(v.level === 'ok' ? 'ok' : v.level, v.level), ' ' + v.name),
        v.checked ? h('span', { text: `замер ${String(v.checked).slice(11, 16)}` + (min >= 0 && min < 1440 ? ` · ${min} мин назад` : '') }) : null),
      h('div', { class: 'vr' }, h('span', { class: 'vk', text: v.disk.mark ? 'Диск ' + v.disk.mark : 'Диск' }),
        h('span', { class: 'vv' + (v.disk.level !== 'ok' ? ' ' + v.disk.level : ''), text: `${gb(v.disk.free_gb)} ГБ своб.` }),
        used != null ? srvBar(used, dt, [dt - T.disk_warn, dt - T.disk_crit], v.disk.level,
          `занято ${gb(used.toFixed(1))} из ${gb(dt)} ГБ; черты — свободно ${T.disk_warn} и ${T.disk_crit} ГБ`) : h('span'),
        spark(v.history && v.history.disk_free_gb, 0, num(dt) ? dt / 4 : Math.max(...((v.history && v.history.disk_free_gb) || [1]).filter(num), 1), v.history && v.history.days)),
      h('div', { class: 'vr' }, h('span', { class: 'vk', text: 'Commit' }),
        h('span', { class: 'vv' + (v.commit.level !== 'ok' ? ' ' + v.commit.level : ''), text: `${v.commit.pct} %${memTxt}` }),
        srvBar(v.commit.pct, 100, [T.commit_warn, T.commit_crit], v.commit.level,
          `занятая виртуальная память ${v.commit.pct} %; черты — ${T.commit_warn} и ${T.commit_crit} %: выше 90 % приложения получают отказ`),
        spark(v.history && v.history.commit_pct, 0, 100, v.history && v.history.days)),
      v.sessions.length || num(v.ram.free_gb) ? h('div', { class: 'vr' }, h('span', { class: 'vk', text: 'ОЗУ' }),
        // сеансов нет (все вышли, замер пришёлся на это время) — свободная память вместо пустой строки
        h('span', { class: 'vv', title: v.sessions.length ? v.sessions.map(x => `${x.user} ${gb(x.gb)} ГБ`).join('\n') : 'на момент замера никто не был в системе',
          text: v.sessions.length ? v.sessions.map(x => `${x.user} ${gb(x.gb)}`).join(' · ') + ' ГБ' : `своб. ${gb(v.ram.free_gb)} ГБ · сеансов нет` }),
        rt ? stack(v.sessions.map((x, i) => ({ cls: 'u' + i, label: x.user, n: x.gb })), rt) : h('span'),
        h('span', { class: 'muted spk0', text: rt ? `из ${gb(rt)} ГБ` : '' })) : null,
      h('div', { class: 'leg' },
        upd != null ? h('span', { text: `аптайм ${gb(upd)} дн.` }) : null,
        h('span', { class: v.reboot_pending ? 'warn' : '', text: v.reboot_pending ? 'ждёт перезагрузки' : 'перезагрузка не нужна', title: 'после обновлений системы' }),
        h('span', { class: v.crashes_14d ? 'warn' : '', text: `аварийных за 14 дн.: ${v.crashes_14d}` }),
        h('span', { class: v.backup.level === 'crit' ? 'crit' : '', text: v.backup.last ? `бэкап ${dm(v.backup.last)}` : 'бэкапа нет' }),
        top.length ? h('span', { title: 'тяжёлые процессы: имя, число экземпляров, память',
          text: 'топ: ' + top.map(x => `${x.name}${x.n > 1 ? '×' + x.n : ''} ${gb(x.gb)}`).join(' · ') + ' ГБ' }) : null));
  }

  // Значок и подпись плана — по полю next из сборщика (nextKey): не выводить из ready/verified/wait.
  // next null: «ждёт вас» без текста `ждёт:` — тоже СТОП; остальное — статус плана. «В работе» с непустым `ждёт:`
  // (next wait) — значок «ждёт», но полоса фаз и подпись «в работе», без СТОПа: СТОП не держит план.
  const NEXT = { verify: { ic: 'ready', txt: 'к проверке', ph: 2 }, close: { ic: 'ready', txt: 'к закрытию', ph: 3 },
                 admit: { ic: 'wait', txt: 'допуск', ph: 3, stop: true }, wait: { ic: 'wait', txt: 'СТОП', ph: 1, stop: true } };
  const WORK_WAIT = { ic: 'wait', txt: 'в работе', ph: 1, stop: false };
  const nextOf = x => { const nx = nextKey(x);
    return nx === 'wait' && x.st === 'в работе' ? (hasWait(x) ? WORK_WAIT : { ic: null, txt: x.st, ph: 1 })
      : NEXT[nx] || (x.st === 'ждёт вас' ? NEXT.wait : { ic: null, txt: x.st, ph: x.st === 'черновик' ? 0 : 1 }); };
  const nextIc = x => nextOf(x).ic, nextTxt = x => nextOf(x).txt, nextPhase = x => nextOf(x).ph;
  const phaseTxt = p => p.phase ? p.phase.text + (p.phase.also_stop ? ` · ещё на СТОПе: ${p.phase.also_stop}` : '') : 'нет открытых планов';
  const stageTxt = p => `${p.stage.lane === '—' ? 'без цикла' : p.stage.lane} · ${p.stage.name}${p.stage.detail ? ' ' + p.stage.detail : ''}`;

  // Технический долг: строка в шкале «Нужно вам» — точка уровня, счёт,
  // ход за неделю и маленький график индекса; щелчок раскрывает столбики 12 недель и диаграмму проектов.
  const DEBT_LV = { ok: 'не растёт', warn: 'растёт или просрочен', crit: 'просрочен долг цены «в»' };
  function debtLine(d, open, toggle) {
    const idx = (d.weeks || []).map(w => w.index);
    return h('div', { class: 'debt', role: 'button', tabindex: 0, 'aria-expanded': String(open),
      title: `индекс долга ${d.index}: сумма весов в/с/н = 3/2/1, просроченный ×2 · ${DEBT_LV[d.level]}\nщелчок — ход по неделям и проекты`,
      onclick: toggle, onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } } },
      dot(d.level, DEBT_LV[d.level]),
      h('span', { class: 'dt', text: d.line }),
      idx.length >= 3 ? spark(idx, 0, Math.max(1, ...idx)) : null);
  }
  // Раскрытие: слева столбики индекса по неделям, справа древовидная диаграмма проектов: площадь —
  // индекс, цвет — худший случай (просрочен «в» / просрочено другое / нет), полоска — доли в/с/н в индексе;
  // щелчок по проекту — его строки с долгом в разделе «Бэклог» (pick).
  const DEBT_TM_H = 150;
  function squarify(items, x, y, w, h) {
    const total = items.reduce((s, i) => s + i.v, 0), out = [];
    let rest = items.filter(i => i.v > 0).map(i => Object.assign({}, i, { a: i.v / total * w * h }));
    const worst = (row, side) => { const s = row.reduce((t, i) => t + i.a, 0), mx = Math.max(...row.map(i => i.a)), mn = Math.min(...row.map(i => i.a));
      return Math.max(side * side * mx / (s * s), s * s / (side * side * mn)); };
    while (rest.length) {
      const side = Math.min(w, h); let row = [rest[0]], best = worst(row, side), k = 1;
      while (k < rest.length) { const nr = row.concat(rest[k]), nw = worst(nr, side); if (nw > best) break; row = nr; best = nw; k++; }
      const s = row.reduce((t, i) => t + i.a, 0);
      if (w >= h) { const cw = s / h; let cy = y; for (const i of row) { const ch = i.a / cw; out.push(Object.assign(i, { x, y: cy, w: cw, h: ch })); cy += ch; } x += cw; w -= cw; }
      else { const rh = s / w; let cx = x; for (const i of row) { const iw = i.a / rh; out.push(Object.assign(i, { x: cx, y, w: iw, h: rh })); cx += iw; } y += rh; h -= rh; }
      rest = rest.slice(k);
    }
    return out;
  }
  function debtMap(d, width, pick) {
    const items = d.items || [];
    const rows = (d.projects || []).map(x => {
      const its = items.filter(i => i.p === x.p), wt = { 'в': 0, 'с': 0, 'н': 0 }, n = { 'в': 0, 'с': 0, 'н': 0 };
      for (const i of its) { wt[i.price] += i.weight; n[i.price] += 1; }
      const ahead = its.filter(i => !i.overdue).map(i => i.due).sort();
      return Object.assign({}, x, { v: x.index, wt, n, oh: its.filter(i => i.overdue && i.price === 'в').length, near: ahead[0] || null });
    });
    const tiles = squarify(rows, 0, 0, width, DEBT_TM_H);
    return h('div', { class: 'dmap', style: `height:${DEBT_TM_H}px` }, tiles.map(r => {
      const lv = r.oh ? 'crit' : r.overdue ? 'warn' : 'ok';
      const size = r.w < 60 || r.h < 34 ? 'xs' : r.w < 110 || r.h < 80 ? 'sm' : '';
      const cnt = `${r.count} ${plural(r.count, 'долг', 'долга', 'долгов')}`;
      const late = r.overdue ? `просрочено ${r.overdue}${r.oh ? ` (в ${r.oh})` : ''}` : r.near ? `ближайший ${dm(r.near)}` : '';
      const go = () => pick(r.p);
      return h('div', { class: ['dtile', lv, size].filter(Boolean).join(' '), role: 'button', tabindex: 0,
        style: `left:${(100 * r.x / width).toFixed(3)}%;top:${r.y.toFixed(1)}px;width:${(100 * r.w / width).toFixed(3)}%;height:${r.h.toFixed(1)}px`,
        title: `${r.p}\nиндекс ${r.index} · ${cnt} · в ${r.n['в']}, с ${r.n['с']}, н ${r.n['н']}` +
          (r.overdue ? `\nпросрочено ${r.overdue}${r.oh ? `, из них цены «в» ${r.oh}` : ''}` : '') +
          (r.near ? `\nближайшая дата впереди ${dm(r.near)}` : '') + '\nщелчок — строки с долгом в «Бэклоге»',
        onclick: go, onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } } },
        h('span', { class: 'tt', text: r.p }),
        size !== 'xs' ? h('b', { text: String(r.index) }) : null,
        size ? null : h('span', { class: 'ds', text: late ? `${cnt} · ${late}` : cnt }),
        size !== 'xs' ? h('span', { class: 'mix' }, [['v', 'в'], ['s', 'с'], ['n', 'н']].filter(([, k]) => r.wt[k])
          .map(([c, k]) => h('i', { class: c, style: `flex:${r.wt[k]}` }))) : null);
    }));
  }
  function debtDetails(d, width, pick) {
    const weeks = d.weeks || [], H = 110, hi = Math.max(1, ...weeks.map(w => w.index));
    const bars = weeks.length < 2 ? h('div', { class: 'muted spk0', text: 'по неделям позже' })
      : h('div', { class: 'wks' }, weeks.map((w, i) => h('div', { class: 'wk' + (i === weeks.length - 1 ? ' cur' : ''),
        title: `неделя с ${dm(w.week)}: индекс ${w.index}, долгов ${w.count}, просрочено ${w.overdue}` },
        h('b', { text: String(w.index) }), h('i', { class: w.overdue ? 'warn' : '', style: `height:${Math.max(1, H * w.index / hi).toFixed(1)}px` }),
        h('span', { text: dm(w.week) }))));
    const has = (d.projects || []).length;
    return h('div', { class: 'debt-x' }, h('div', { class: 'ml muted', text: 'Индекс долга по неделям' }),
      h('div', { class: 'ml muted', text: 'По проектам: площадь — индекс, цвет — просрочка, полоска — доли в/с/н' }), bars,
      has ? debtMap(d, Math.max(200, width), pick) : h('div', { class: 'muted', text: 'долгов нет' }),
      has ? h('div', { class: 'dleg muted' },
        h('span', {}, h('i', { class: 'lg crit' }), 'просрочен «в»'), h('span', {}, h('i', { class: 'lg warn' }), 'просрочено «с» или «н»'),
        h('span', {}, h('i', { class: 'lg ok' }), 'просрочки нет'),
        h('span', {}, h('i', { class: 'lg v' }), 'в'), h('span', {}, h('i', { class: 'lg s' }), 'с'), h('span', {}, h('i', { class: 'lg n' }), 'н'),
        h('span', { text: 'щелчок — строки с долгом в «Бэклоге»' })) : null);
  }

  // resumed — страница обновила себя сама (раз в минуту): выбор пользователя остаётся
  function startState(saved, resumed) {
    const st = Object.assign({ q: '', work: true, xp: {}, xb: {}, err: false }, saved);
    st.open = Object.assign({ time: true, lNow: true, lSoon: true, lRun: true, lExt: true, lParked: true, lSig: false, proj: false, bl: false, debt: false },
      saved.open);
    st.more = st.more || {};  // раскрытые «… ещё N» групп полос
    st.xs = st.xs || {};      // раскрытые сессии планов
    st.win = st.win === 24 ? 24 : 6;
    if (!resumed) {
      st.personal = false; // личные проекты при каждом открытии выключены
      st.work = true;      // рабочие — при каждом открытии включены: сохранённое «Рабочие» выкл. при сброшенных «Личных» давало пустой монитор
      st.sel = [];         // выбор проектов (щелчок по имени в полосе) — до закрытия вкладки
    }
    st.sel = st.sel || [];
    return st;
  }

  // ── пульт ─────────────────────────────────────────────────────────────────────────────────────────────────
  function mount(root, data, host) {
    host = host || browserHost();
    const saved = (host.getState && host.getState()) || {};
    const st = startState(saved, Boolean(host.resumed && host.resumed()));
    const save = () => host.setState && host.setState(st);
    let D0 = data, P0 = new Map();      // данные и видимые проекты последней отрисовки
    // демо собрано на свой день (data.now): «сейчас» отрисовки — оттуда, иначе шкала и «N мин назад» уходят в настоящую дату
    const nowAt = () => D0 && D0.demo && D0.now ? new Date(String(D0.now).replace(' ', 'T')) : host.now ? host.now() : new Date();
    const clock = when => clockAt(when, nowAt());
    const runIn = (cmd, p) => host.run(cmd, p ? { project: p.n, path: p.path } : null);

    const toggleDebt = () => { st.open.debt = !st.open.debt; save(); render(); };
    // щелчок по проекту в диаграмме долга: раздел «Бэклог» раскрыт, в нём только строки этого проекта с долгом
    let scrollBl = false;
    // диаграмма показывает все проекты, а «Бэклог» — с фильтрами: проект щелчка должен пройти «Рабочие/Личные», выбор проектов и строку фильтра
    const pickDebt = name => {
      const p = D0.projects.find(x => x.n === name);
      if (p && p.personal) st.personal = true; else st.work = true;
      if (st.sel.length && !st.sel.includes(name)) st.sel = [];
      if (st.q && !name.toLowerCase().includes(st.q.trim().toLowerCase())) st.q = '';
      st.debtP = name; st.open.bl = true; scrollBl = true; save(); render();
    };
    function render() {
      const data = D0, now = nowAt(), today = data.today;
      const P = new Map(data.projects.map(p => [p.n, p]));
      const q = st.q.trim().toLowerCase();
      const projOK = name => { const p = P.get(name); return p && p.personal ? st.personal : st.work; };
      const match = (...ss) => !q || ss.some(x => String(x || '').toLowerCase().includes(q));
      const tasks = data.tasks.filter(x => projOK(x.p) && match(x.p, x.t));
      const projects = data.projects.filter(p => projOK(p.n) && match(p.n));
      P0 = new Map(data.projects.filter(p => projOK(p.n)).map(p => [p.n, p]));
      const sigs = projects.flatMap(p => p.sig.map(s => Object.assign({ p: p.n }, s)));

      const kids = [];
      // шапка — одна строка: название, свежесть, фильтр, «Рабочие / Личные», в браузере, пересобрать
      const old = today !== iso(now) && !data.demo;
      kids.push(h('div', { class: 'top' },
        h('h2', { text: 'Монитор проектов' }),
        data.demo ? h('span', { class: 'meta demo', text: 'демо', title: 'встроенные проекты СтальКонструкт-Демо; своя папка — настройка cycleWelcome.projectsRoot' }) : null,
        h('span', { class: 'meta', title: 'собирается при открытии вкладки и по кнопке «Пересобрать»',
          text: `собрано ${String(data.generated).slice(11, 16)} · ${ago(data.generated, data.demo ? (host.now ? host.now() : new Date()) : now)}` }),
        old ? h('span', { class: 'meta old', text: `данные за ${dm(today)}` }) : null,
        h('span', { class: 'sp' }),
        h('input', { type: 'search', placeholder: 'Фильтр', value: st.q, 'aria-label': 'Фильтр: проект или текст задачи',
          oninput: e => { st.q = e.target.value; save(); render(); } }),
        h('button', { class: 'tog', 'aria-pressed': String(st.work), onclick: () => { st.work = !st.work; save(); render(); } }, 'Рабочие'),
        h('button', { class: 'tog', 'aria-pressed': String(st.personal), onclick: () => { st.personal = !st.personal; save(); render(); } }, 'Личные'),
        host.openBrowser ? h('button', { class: 'ib', title: 'Монитор в браузере', 'aria-label': 'Монитор в браузере', onclick: () => host.openBrowser() }, icon('win')) : null,
        host.rebuild ? h('button', { class: 'ib', title: 'Пересобрать: python пульт/собрать.py', 'aria-label': 'Пересобрать', onclick: () => host.rebuild() }, icon('refresh')) : null));

      // команды и окна одной строкой. Окна — в порядке последнего открытия (слева — последнее), имя — 6 букв;
      // ссылок столько, сколько влезает до кнопки «Все окна…» у правого края (fitWindows после отрисовки)
      // «Рабочие»/«Личные» фильтруют и окна: окно проекта — по его проекту, общие окна папки проектов — всегда;
      // «Все окна…» — полный список, чтобы скрытое фильтром окно оставалось доступным
      const wsAll = data.workspaces || [];
      const wsShown = wsAll.filter(w => !w.folder || projOK(w.folder));
      const short = t => t.length > 6 ? t.slice(0, 6) + '…' : t;
      kids.push(h('div', { class: 'bar-row' },
        (data.commands || []).map(c => h('button', { class: 'btn', title: `${c.prompt}${c.hint ? ' — ' + c.hint : ''}\nОткроет вкладку Claude Code с набранным запросом`,
          onclick: () => runIn(c, null) }, icon('run'), c.title)),
        wsAll.length ? [h('span', { class: 'sep' }), h('span', { class: 'muted', style: 'font-size:12px', text: 'Окна:' }),
          h('span', { class: 'wins' }, wsShown.map(w => h('a', { class: 'wl', tabindex: 0,
            title: `${w.label}\n${w.path}${w.used ? '\nоткрывалось ' + dm(w.used) + ' ' + w.used.slice(11, 16) : ''}\nОткрыть в новом окне VS Code`,
            onclick: () => host.openWindow && host.openWindow(w.path) }, short(w.label)))),
          h('button', { class: 'btn wall', title: 'Все workspace — список с поиском', onclick: () => host.pickWindow ? host.pickWindow(wsAll) : null }, `Все окна… ${wsAll.length}`)] : null));

      // шкалы — по отфильтрованным данным: фильтр действует на всё, что ниже него
      const att = tasks.filter(x => x.reasons.some(r => ATT.includes(r.kind)));
      const byK = k => att.filter(x => primary(x).kind === k).length;
      const p1 = tasks.filter(x => x.pr === 'P1' && ACTIVE.has(x.st)).length, lim = data.thresholds['лимит_P1'];
      const plans = tasks.filter(x => x.st !== 'бэклог');
      const work = plans.filter(x => x.st === 'в работе').length;
      const staleP = plans.filter(x => x.reasons.some(r => r.kind === 'stale')).length;
      const bl = tasks.filter(x => x.st === 'бэклог'), blStale = bl.filter(x => x.reasons.some(r => r.kind === 'stale')).length;
      const srvWhy = (data.server && data.server.why) || [];
      const tileWhy = srvWhy.length;   // плитка сервера — не по фильтрам
      // «Нужно вам» — только строки полосы «Нужно вам сейчас», остальное с причинами — предупреждения;
      // данные без полос (сборщик 2.0) — по-старому, всё вместе
      const laned = !!(data.counts && 'warnings' in data.counts), crits = sigs.filter(s => s.уровень === 'crit').length;
      const nowT = tasks.filter(x => x.lane === 'now');
      const nowN = laned ? nowT.length + crits : null;
      const warnN = laned ? att.filter(x => x.lane !== 'now').length + sigs.length - crits + tileWhy : null;
      // полоса и легенда — о том же, что крупное число: строки «Нужно вам сейчас» по главной причине; «запустить» без причины
      const kindN = k => laned ? nowT.filter(x => (primary(x) || { kind: 'start' }).kind === k).length : byK(k);
      const parts = [{ cls: 'crit', label: 'просрочено', n: kindN('crit') }, { cls: 'wait', label: 'ждёт вас', n: kindN('wait') },
        { cls: 'ready', label: 'к проверке', n: kindN('ready') }, { cls: 'warn', label: 'внимание', n: kindN('warn') },
        ...(laned ? [{ cls: 'stale', label: 'запустить', n: kindN('start') + (nowN - nowT.length - crits) }] : []),
        { cls: 'sig', label: 'сигналы', n: laned ? crits : sigs.length + tileWhy }];
      const scale = Math.max(lim + 2, p1);
      const legend = ps => h('div', { class: 'leg' }, ps.filter(p => p.n).map(p => h('span', {}, h('i', { style: `background:var(--p-${COLOR[p.cls]})` }), `${p.label} ${p.n}`)));
      kids.push(h('div', { class: 'meters' + (data.server ? ' has-srv' : '') },
        h('div', { class: 'meter' }, h('div', { class: 'ml' }, h('span', { text: 'Нужно вам' })),
          h('div', { class: 'mv', title: laned ? 'строки «Нужно вам сейчас»: решить, проверить, запустить' : null },
            String(laned ? nowN : att.length + sigs.length + tileWhy), laned ? h('small', { text: ` · предупреждений ${warnN}` }) : null), stack(parts), legend(parts),
          data.debt ? debtLine(data.debt, st.open.debt, toggleDebt) : null),
        h('div', { class: 'meter work' }, h('div', { class: 'ml' }, h('span', { text: 'Задачи' }), h('span', { text: `в работе ${work}` })),
          h('div', { class: 'vr', title: 'P1 в работе, ждёт вас или утверждён; черта — лимит' }, h('span', { class: 'vk', text: 'P1' }),
            h('span', { class: 'vv' + (p1 > lim ? ' crit' : '') }, String(p1), h('small', { class: 'muted', text: ` / ${lim}` })),
            h('span', { class: 'track' }, h('span', { class: 'fill' + (p1 > lim ? ' over' : ''), style: `width:${(100 * p1 / scale).toFixed(1)}%` }),
              h('span', { class: 'tick', style: `left:${(100 * lim / scale).toFixed(1)}%`, title: `лимит ${lim}` }))),
          h('div', { class: 'vr' }, h('span', { class: 'vk', text: 'Планы' }), h('span', { class: 'vv', text: String(plans.length) }),
            stack([{ cls: 'stale', label: 'без движения', n: staleP }], plans.length), h('span', { class: 'muted vn', text: `стоит ${staleP}` })),
          h('div', { class: 'vr' }, h('span', { class: 'vk', text: 'Бэклог' }), h('span', { class: 'vv', text: String(bl.length) }),
            stack([{ cls: 'stale', label: 'устарело', n: blStale }], bl.length), h('span', { class: 'muted vn', text: `устар. ${blStale}` })),
          h('div', { class: 'leg' }, h('span', { text: `без срока ${plans.filter(x => !x.due).length}` }))),
        data.server ? serverTile(data.server, now) : null,
        data.servers ? servers(data.servers, now) : null));
      if (data.debt && st.open.debt) kids.push(debtDetails(data.debt, (root.clientWidth || 900) - 320, pickDebt));

      // выбор проектов (щелчок по имени проекта в строке полосы) — по ИЛИ; действует на шкалу, полосы и оба списка
      const sel = new Set(st.sel.filter(n => data.projects.some(p => p.n === n) && projOK(n)));
      const inSel = n => !sel.size || sel.has(n);
      // сигналы сервера — как плитка: ни фильтры, ни выбор проектов их не прячут
      const srvSig = srvWhy.map(w => ({ p: data.server.name, текст: w.text, уровень: w.kind, дата: String(data.server.checked || '').slice(0, 10) }));
      const tasksB = tasks.filter(x => inSel(x.p)), projectsB = projects.filter(p => inSel(p.n)),
        sigsB = sigs.filter(x => inSel(x.p)).concat(srvSig);
      const blB = tasksB.filter(x => x.st === 'бэклог');
      const blStaleB = blB.filter(x => x.reasons.some(r => r.kind === 'stale')).length;
      if (sel.size) kids.push(h('div', { class: 'selbar' }, h('span', { class: 'muted', text: `Фильтр: ${[...sel].join(' или ')} — шкала, полосы и списки показывают только их` }),
        h('button', { class: 'btn', onclick: () => { st.sel = []; render(); } }, 'Сбросить')));
      const shown = x => projOK(x.p) && inSel(x.p) && match(x.p, x.t);
      // данные могла собрать прежняя версия сборщика (2.0) — без полос: шкалы и полос нет, остальное как есть
      const old2 = tasks.some(x => x.st !== 'бэклог' && x.lane === undefined);
      if (old2) kids.push(h('div', { class: 'sec old-data' }, h('div', { class: 'empty' }, 'Данные собраны прежней версией монитора: шкалы и полос в них нет. Пересоберите монитор. ',
        host.rebuild ? h('button', { class: 'btn', onclick: () => host.rebuild() }, icon('refresh'), 'Пересобрать') : null)));
      else kids.push(timeline(data, tasksB, shown, now), laneHead(),
        ...lanes(tasksB, sigsB, (data.live || []).filter(s => s && !s.plan && shown({ p: s.p, t: '' })), now, P, data.live_hint));
      const hc = c => projectsB.filter(p => p.health === c).length;
      kids.push(section('proj', 'Проекты', projectsB.length,
        `красных ${hc('red')} · жёлтых ${hc('yellow')} · зелёных ${hc('green')} · спят ${hc('grey')}`, () => projList(projectsB, tasksB)));
      kids.push(section('bl', 'Бэклог', blB.length, `устарело ${blStaleB}`, () => backlog(blB)));
      kids.push(errorsLine((data.errors || []).filter(e => projOK(e.p) && inSel(e.p))));

      // данные приходят сами (раз в 2 мин): набор в фильтре не обрывается
      const was = root.querySelector('input[type=search]');
      const caret = was && was === document.activeElement ? [was.selectionStart, was.selectionEnd] : null;
      root.replaceChildren(...kids);
      const search = caret && root.querySelector('input[type=search]');
      if (search) { search.focus(); [search.selectionStart, search.selectionEnd] = caret; }
      fitWindows();
      if (scrollBl) { scrollBl = false; const b = root.querySelector('.debtsel'); if (b && b.scrollIntoView) b.scrollIntoView({ block: 'start' }); }
    }

    // Строка «Окна»: показать столько ссылок, сколько помещается до кнопки «Все окна…»; остальные — в ней.
    function fitWindows() {
      const box = root.querySelector('.wins');
      if (!box) return;
      const links = [...box.children];
      links.forEach(a => { a.hidden = false; });
      const right = box.getBoundingClientRect().right;
      let cut = false;
      for (const a of links) { cut = cut || a.getBoundingClientRect().right > right + 0.5; a.hidden = cut; }
    }
    if (typeof ResizeObserver === 'function') new ResizeObserver(() => fitWindows()).observe(root);

    // lamp — цвет полосы в шапке; extra — кнопки в шапке справа (не внутри кнопки раздела)
    function section(id, title, n, sum, body, lamp, extra) {
      const open = !!st.open[id];
      const sec = h('div', { class: 'sec' + (open ? '' : ' closed') + (open && extra ? ' with-x' : '') },
        h('button', { class: 'sh', 'aria-expanded': String(open), onclick: () => { st.open[id] = !open; save(); render(); } },
          h('span', { class: 'chev' }, icon('chev')), lamp ? h('i', { class: 'lamp', style: `background:var(--p-${lamp})` }) : null,
          h('span', { class: 't', text: title }), h('span', { class: 'sum', text: sum }),
          h('span', { class: 'badge', text: String(n) })),
        open && extra ? h('span', { class: 'sh-x' }, extra) : null);
      if (open) sec.append(h('div', { class: 'sb' }, body()));
      return sec;
    }

    function acts(cmd, p) {
      if (!cmd) return h('span', { class: 'acts' });
      return h('span', { class: 'acts' },
        h('button', { class: 'ab', title: `${cmd.title}\n${cmd.prompt}\n— терминал в папке проекта`, onclick: e => { e.stopPropagation(); runIn(cmd, p); } }, icon('term')),
        h('button', { class: 'ab', title: 'Скопировать команду', onclick: e => { e.stopPropagation(); host.copy(cmd.prompt); } }, icon('copy')));
    }
    const onEnter = e => e.key === 'Enter' && e.target === e.currentTarget;      // Enter на кнопке внутри строки — дело кнопки
    const rowOpen = file => file ? { tabindex: 0, onclick: () => host.open(file), onkeydown: e => { if (onEnter(e)) host.open(file); } } : { tabindex: 0 };

    // ── полосы состояний ──────────────────────────────────────────────────────────────────────────────────────
    const pick = n => { st.sel = st.sel.includes(n) ? st.sel.filter(x => x !== n) : st.sel.concat(n); render(); };
    const COLS = [['сесс.', '▸ N — сессии по плану; щелчок раскрывает их подчинёнными строками'], [''], ['проект', 'щелчок по имени — только этот проект, повторный — сбросить'], ['задача'],
      ['нужно от вас'], ['ждёт', 'дней без движения'], ['ваше вр.', 'ваше время на действие'], ['шаги'], ['30 дн.', 'активность за 30 дней: коммиты с меткой плана и сессии по плану'],
      ['прогноз', 'по оставшимся шагам: обычно и не дольше (85 % случаев)'], ['срок'], ['↗', '↗ — последняя сессия выполнения; ● — сессия идёт']];
    const laneHead = () => h('div', { class: 'colh r-ln' }, COLS.map(([text, title], i) => h('span', { class: 'c' + i, text, title })));
    const cell = (i, text, title, cls) => h('span', { class: `c${i}${cls ? ' ' + cls : ''}`, text: text || '', title: title === undefined ? text || null : title });
    // не проект (сигнал сервера) или проект, скрытый фильтром, — просто текстом: выбрать его нечем показать
    const okMinutes = () => ((D0.thresholds || {})['нужно_вам_минуты'] || {})['ок'] || 1;
    const projCell = x => !P0.has(x.p) ? cell(2, x.p) : h('span', { class: 'c2' }, h('button', { class: 'pjb' + (st.sel.includes(x.p) ? ' on' : ''), title: `${x.p}\nщелчок — только этот проект, повторный — сбросить`,
      onclick: e => { e.stopPropagation(); pick(x.p); } }, x.p));
    const dueCell = (x, today) => {
      const late = x.due && x.due < today;
      return cell(10, late ? `срок прошёл ${days(x.due, today)} дн.` : x.due ? 'срок ' + dm(x.due) : '', x.due ? 'срок ' + dm(x.due) : null, late ? 'late' : '');
    };
    const openCell = x => {
      const sid = x.live_sid || x.session, s = (x.sessions || []).find(y => y.sid === sid) || (x.live_sid ? { sid } : null);
      if (!s) return h('span', { class: 'c11' });
      // сессия могла перейти на другой план: идёт сейчас — не открывается и отсюда
      return x.live_sid || s.live ? liveMark() : h('button', { class: 'c11 so', 'aria-label': 'Открыть последнюю сессию выполнения', title: `последняя сессия выполнения: ${sessWhen(s)}\nclaude --resume`,
        onclick: e => { e.stopPropagation(); openSession(s, P0.get(x.p)); } }, '↗');
    };
    const liveMark = () => h('span', { class: 'c11 so on', title: 'сессия идёт сейчас — второй раз не открывается', onclick: e => e.stopPropagation() }, '●');
    // без openSession — вкладка VS Code прежней версии; папка сессии не записана — папка её проекта
    const openSession = (s, p) => host.openSession && host.openSession(Object.assign({}, s, { cwd: s.cwd || (p && p.path) || '' }));
    const toggleXs = id => { st.xs[id] = !st.xs[id]; save(); render(); };
    const kidsCell = (id, n, what) => n ? h('button', { class: 'c0 tg', 'aria-expanded': String(!!st.xs[id]), title: `${what}: ${n} · щелчок раскроет список`,
      onclick: e => { e.stopPropagation(); toggleXs(id); } }, `${st.xs[id] ? '▾' : '▸'} ${n}`) : h('span', { class: 'c0' });

    function laneRow(x, ic, P, max, o) {
      const f = x.forecast, p = P.get(x.p), why = (o && o.why) || whyText(x);
      // ваше время — как на шкале: по истории СТОПов; действия нет на шкале — минуты вида из порогов
      const now1 = f && f.need && (f.items || []).find(i => i.state === 'me' && i.name === f.need.text);
      const price = now1 && x.lane === 'now' ? now1.p50 : x.minutes != null ? x.minutes : x.lane_group === 'start' ? okMinutes() : null;
      const cost = price != null ? `${price} мин${x.unblock ? ` → ${x.unblock} ${plural(x.unblock, 'шаг', 'шага', 'шагов')}` : ''}` : '';
      const tip = [x.t, `${x.st} · ${x.pr}${x.step ? ` · шаги ${x.step.join('/')}` : ''}`, ...x.reasons.map(r => r.text), cost && 'ваше время: ' + cost, etaText(x, f) && 'прогноз: ' + etaText(x, f), x.file];
      return [h('div', Object.assign({ class: 'row r-ln' + (x.lane === 'parked' ? ' off' : '') }, rowOpen(x.file)),
        kidsCell(x.id, (x.sessions || []).length, 'сессии по плану'), h('span', { class: 'c1 ln-ic ' + (o && o.cls || x.lane || ''), text: ic }), projCell(x),
        h('span', { class: 'c3 tt', text: x.t, title: tip.filter(Boolean).join('\n') }),
        h('span', { class: 'c4', title: why + (cost ? '\n' + cost : '') }, (o && o.bold) ? h('b', { text: o.bold + ' ' }) : null, h('span', { class: 'wt', text: why }), acts(taskCmd(x, p), p)),
        x.wait_age != null
          ? cell(5, `${x.wait_age} дн.`, `ждёт вас ${x.wait_age} дн.${x.wait_since ? ' — с ' + dm(x.wait_since) : ''}${x.age != null ? `
без движения ${x.age} дн.` : ''}`, x.wait_mark === `>${Math.max(...((D0.thresholds || {})['ждёт_пометки_дней'] || [30]))}` ? 'crit' : x.wait_mark ? 'stale' : '')
          : cell(5, x.age != null ? `${x.age} дн.` : '', x.age != null ? `без движения ${x.age} дн.${x.limit != null ? `, порог ${x.limit}` : ''}` : null, x.limit != null && x.age > x.limit ? 'stale' : ''),
        cell(6, price != null ? `${price} мин` : '', cost || null),
        h('span', { class: 'c7' }, x.step ? progress(x) : null), h('span', { class: 'c8' }, x.activity ? activity(x, max, 68) : null),
        cell(9, etaText(x, f)), dueCell(x, D0.today), openCell(x)),
        st.xs[x.id] ? (x.sessions || []).map(s => sessRow(s, x)) : null];
    }
    const whyText = x => {
      const f = x.forecast, s = f && f.step;
      if (x.lane === 'running' && s && !(x.bg && x.bg.est && x.bg.est.over)) {        // фон дольше всех прогонов — тревога из lane_why
        return `${s.key} идёт ${s.elapsed} мин${s.over ? ' — дольше обычного' : s.p50 ? ` (обычно ${s.p50})` : ''}${x.live === 'вероятно' ? ' · вероятно' : ''}`;
      }
      return x.lane_why || (primary(x) ? primary(x).text : '');
    };
    function etaText(x, f) {
      if (!f) return '';
      if (f.why) return f.why;
      const work = f.minutes_p50 ? `≈${dur(f.minutes_p50)}, не дольше ${dur(f.minutes_p85)}` : 'сразу';
      if (x.lane_group === 'start') return `${work} после запуска`;
      if (x.lane === 'now') return `${work} после вашего ответа`;
      return f.eta_p50 ? `${f.end} ≈${clock(f.eta_p50)}, не позже ${clock(f.eta_p85)}` : '';
    }
    const ROLE = { 'план': 'yellow', 'выполнение': 'green', 'проверка': 'blue' };
    const sessWhen = s => { const a = new Date(s.start), b = new Date(s.end); return `${dm(iso(a))} ${hm(a)}–${iso(a) === iso(b) ? hm(b) : dm(iso(b)) + ' ' + hm(b)}`; };
    function sessRow(s, x) {
      const end = new Date(s.end), back = days(iso(end), D0.today), color = `var(--p-${ROLE[s.role] || 'grey'})`;
      const did = s.steps && s.steps.length ? `${plural(s.steps.length, 'шаг', 'шаги', 'шаги')} ${ranges(s.steps)} ✓` : s.role === 'план' ? 'правка плана' : s.role;
      return h('div', { class: 'row r-ln kid', tabindex: 0, title: `${sessWhen(s)}\n«${s.prompt || ''}»`, onclick: () => s.live || openSession(s, P0.get(x.p)), onkeydown: e => { if (onEnter(e) && !s.live) openSession(s, P0.get(x.p)); } },
        h('span', { class: 'c0' }), cell(1, '└', null), h('span', { class: 'c2', style: 'color:' + color, text: s.role }), cell(3, `«${String(s.prompt || '').replace(/\s+/g, ' ')}»`),
        cell(4, did), cell(5, dm(iso(end))), cell(6, dur(s.minutes).replace('мин', 'м')), cell(7, `${hm(new Date(s.start))}–${hm(end)}`, sessWhen(s)),
        h('span', { class: 'c8' }, back >= 0 && back < 30 ? h('i', { class: 'day', style: `left:${(100 * (29 - back) / 30).toFixed(1)}%;background:${color}`, title: 'день сессии на графике: ' + dm(iso(end)) }) : null),
        cell(9, s.live ? '● идёт сейчас' : s.sid === x.session ? '← ↗ в строке плана' : '', null, 'mk'), cell(10, ''),
        s.live ? liveMark() : h('button', { class: 'c11 so', 'aria-label': 'Открыть сессию', title: 'открыть эту сессию: claude --resume', onclick: e => { e.stopPropagation(); openSession(s, P0.get(x.p)); } }, '↗'));
    }

    const LANE_IC = { check: '✓', decide: '⏸', start: '▶', backlog: '◇', soon: '◆', running: '●', external: '⧗', parked: '‖' };

    // hint — data.live_hint: тихая подпись под полосой «Агент работает» (как увидеть идущие ответы), и когда полоса пуста
    function lanes(tasks, sigs, loose, now, P, hint) {
      const plans = tasks.filter(x => x.st !== 'бэклог'), max = actMax(plans.filter(x => x.activity));
      const by = (a, b) => (b.score || 0) - (a.score || 0) || prRank(a.pr) - prRank(b.pr) || String(a.due || '9').localeCompare(String(b.due || '9'));
      const of = lane => plans.filter(x => x.lane === lane).sort(by), row = x => laneRow(x, LANE_IC[x.lane_group] || LANE_IC[x.lane], P, max, { cls: x.lane_group || x.lane });
      // группа «Нужно вам»: первые limit строк, остальные — по «… ещё N»
      const group = (id, title, rows, limit, draw) => {
        if (!rows.length) return null;
        const all = st.more[id], part = all ? rows : rows.slice(0, limit), rest = rows.length - limit;
        return [h('div', { class: 'ln-g', 'data-group': id }, title, h('span', { class: 'badge', text: String(rows.length) })), part.map(draw),
          rest > 0 ? h('button', { class: 'ln-more', onclick: () => { st.more[id] = !all; save(); render(); } }, all ? 'свернуть ▴' : limit ? `… ещё ${rest} ▾` : `показать ${rest} ▾`) : null];
      };
      const sigRow = s => h('div', { class: 'row r-ln', tabindex: 0, title: `${s.текст} (${s.дата || ''})` }, h('span', { class: 'c0' }),
        h('span', { class: 'c1 ic ' + (s.уровень === 'crit' ? 'crit' : 'sig') }, icon(s.уровень === 'crit' ? 'crit' : 'sig')), projCell(s), h('span', { class: 'c3 tt', text: s.текст }),
        cell(4, 'сигнал автомата'), cell(5, ''), cell(6, ''), cell(7, ''), cell(8, ''), cell(9, ''), cell(10, s.дата ? dm(s.дата) : ''), cell(11, ''));
      const mine = of('now'), g = k => mine.filter(x => x.lane_group === k);
      const bl = tasks.filter(x => x.st === 'бэклог' && x.lane === 'now').sort(by), crit = sigs.filter(s => s.уровень === 'crit');
      const empty = text => h('div', { class: 'empty', text });
      const soonRow = x => { const n = x.forecast && x.forecast.need; return laneRow(x, LANE_IC.soon, P, max, n ? { cls: 'soon', bold: `вы нужны ≈${clock(n.at)}`, why: `не позже ${clock(n.p85)} · ${n.text}` } : { cls: 'soon' }); };
      const looseRow = s => h('div', { class: 'row r-ln', tabindex: 0, title: 'план сессии неизвестен' }, h('span', { class: 'c0' }), h('span', { class: 'c1 ln-ic running', text: '●' }), projCell(s),
        h('span', { class: 'c3 tt muted', text: 'сессия без плана' }), cell(4, s.bg ? `фон: ${s.bg.desc || ''}, с ${hhmm(s.bg.since)}` : `идёт с ${hhmm(s.since)}`), cell(5, ''), cell(6, ''), cell(7, ''), cell(8, ''), cell(9, ''), cell(10, ''), cell(11, ''));
      const running = of('running'), needAt = x => (x.forecast && x.forecast.need && x.forecast.need.at) || '9', soon = of('soon').sort((a, b) => needAt(a).localeCompare(needAt(b))), ext = of('external'), parked = of('parked');
      const sec = (id, title, n, sum, lamp, rows, none, after) => section(id, title, n, sum, () => [rows.length ? rows : empty(none), after || null], lamp);
      const hintRow = hint ? h('div', { class: 'ln-hint', text: String(hint) }) : null;
      return [
        section('lNow', 'Нужно вам сейчас', mine.length + crit.length, 'ваш ход: проверить, решить, запустить', () => {
          const out = [crit.map(sigRow), group('check', '✓ проверить или допустить', g('check'), 8, row),
            group('decide', '⏸ решить: СТОП, вопрос, действие', g('decide'), 8, row), group('start', '▶ запустить: агент ждёт «продолжай»', g('start'), 8, row),
            group('backlog', '◇ задачи бэклога и долги: просрочено', bl, 0, row)];
          return out.some(x => x && x.length) ? out : empty('Ничего не ждёт вас.');
        }, 'yellow'),
        sec('lSoon', 'Скоро понадобитесь', soon.length, `агент работает, вы нужны в ближайшие ${(D0.thresholds || {})['скоро_понадобитесь_часов'] || 2} ч`, 'orange', soon.map(soonRow), 'Таких планов нет.'),
        sec('lRun', 'Агент работает', running.length + loose.length, 'живая сессия, вы понадобитесь позже', 'green', [...running.map(row), ...loose.map(looseRow)], 'Планов в работе у агента нет.', hintRow),
        sec('lExt', 'Ждёт внешнего', ext.length, 'ответ, данные или замер не от вас', 'blue', ext.map(row), 'Ничего.'),
        sec('lParked', 'На стопе / отложено', parked.length, 'черновики и отложенные планы', 'grey', parked.map(row), 'Ничего.'),
        sec('lSig', 'Сигналы автомата', sigs.length, (crit.length ? `критичных ${crit.length} — подняты в «Нужно вам»` : 'критичных нет'), 'purple', sigs.map(sigRow), 'Сигналов нет.'),
      ];
    }

    // ── шкала «Когда понадобитесь»: строка на план — оставшиеся шаги, ваши действия очередью, хвост до P85 ──────────
    function timeline(data, rows, shown, now) {
      // левый край — «сейчас» с округлением вниз до четверти часа: от начала часа слева оставалась бы пустая полоса до 59 мин
      const T0 = new Date(now); T0.setMinutes(Math.floor(T0.getMinutes() / 15) * 15, 0, 0);
      const H = 3600000, W = st.win * H, at = s => new Date(String(s).replace(' ', 'T'));
      const pos = d => Math.max(0, Math.min(100, 100 * (d - T0) / W)), pct = d => pos(d).toFixed(2) + '%', inWin = d => d - T0 < W;
      const width = root.clientWidth || 1000, room = Math.max(200, width - (width <= 918 ? 236 : 406));
      const seg = (a, b, cls, tip, text, extra) => inWin(a) && b > T0 ? h('i', { class: 'tl-s ' + cls, title: tip, style: `left:${pct(a)};width:calc(${(pos(b) - pos(a)).toFixed(2)}% - 1px);${extra || ''}` }, text || null) : null;
      const list = rows.filter(x => x.forecast && x.forecast.on_scale && x.st !== 'бэклог');
      list.sort((a, b) => String(b.active || '').localeCompare(String(a.active || '')));      // сверху — где работали последним
      const left = text => h('span', { class: 'tl-n', text });

      const line = x => {
        const f = x.forecast, holds = [], segs = [], marks = [];
        const items = f.items || [];
        for (const i of items) {
          if (!i.a) continue;
          // open — фон дольше всех своих прогонов: конец неизвестен, отрезок до края окна
          const a = at(i.a), b = i.open ? new Date(+T0 + W) : at(i.b), ready = at(i.ready), span = i.open ? `с ${clock(i.a)}, конец неизвестен` : `${clock(i.a)}–${clock(i.b)}`;
          if (i.state === 'me') {
            if (a > ready) holds.push(seg(ready, a, 'hold', `${i.name}: ждёт с ${clock(i.ready)}, вы заняты до ${clock(i.a)}`));
            segs.push(seg(a, b, 'me', `${i.name} · ваша работа ≈${i.p50} мин · ${span}`));
            const tip = `${i.name} · с ${clock(i.ready)}, ваша работа ≈${i.p50} мин`, same = marks.find(m => +m.d === +ready);
            if (same) same.tip += '\n' + tip; else marks.push({ d: ready, ic: '◆', cls: 'mine', tip });      // два действия с одного момента — один знак
          } else {
            segs.push(seg(a, b, i.state, `${i.name}${i.open ? '' : ` · ≈${i.p50} мин`} · ${span}` + (i.state === 'run' ? ' · идёт' : i.state === 'bg' && x.bg ? ` · фон: ${x.bg.desc || ''}, с ${hhmm(x.bg.since)} · ждёт отчёта`
              + (x.bg.est && x.bg.est.over ? ` · идёт дольше всех прогонов (макс. ${x.bg.est.max} мин)` : i.open ? '' : x.bg.est ? ` · срок ${x.bg.est.basis}` : ' · срок по истории шагов') : i.state === 'after' ? ' · после вашего ответа' : '')));
          }
        }
        let label = f.why || '', end = items.reduce((m, i) => i.b && i.b > m ? i.b : m, ''), from = end ? at(end) : now;
        if (f.eta_p50) {
          const e = at(f.eta_p50), l = at(f.eta_p85);
          segs.push(seg(e, l, 'tail', `может затянуться: не позже ${clock(f.eta_p85)} (85 % случаев)`));
          marks.push({ d: e, ic: '✓', cls: 'end', tip: `${f.end} · ≈${clock(f.eta_p50)}, не позже ${clock(f.eta_p85)}` });
          label = `${f.end} ≈${clock(f.eta_p50)}, не позже ${clock(f.eta_p85)}`; from = l;
        }
        // за окном — ближайшее ваше действие, нет его — конец плана; прошлое левее края шкалы («сейчас» вниз до 15 мин) не рисуем
        const out = marks.filter(m => !inWin(m.d)), off = out.find(m => m.cls === 'mine') || out[0];
        // открытый отрезок тянется до края окна — подпись легла бы поверх штриховки; она есть в подсказке и в полосе
        const free = room * (1 - pos(from) / 100) - (off ? 120 : 0) - 8;
        const live = x.lane === 'running' || x.lane === 'soon';
        return h('div', { class: 'tl-r', 'data-id': x.id, tabindex: 0, onclick: () => x.file && host.open(x.file), onkeydown: e => { if (e.key === 'Enter' && x.file) host.open(x.file); } },
          h('span', { class: 'tl-l', title: `${x.p} · ${x.t}\n${live ? 'агент работает' : 'ждёт вас'}${f.need ? `\nближайшее ваше: ${f.need.text} ≈${clock(f.need.at)}` : ''}\nвашей работы ≈${dur(f.mine)}${label ? '\n' + label : ''}${x.active ? `\nпоследняя активность: ${x.active.length > 10 ? clock(x.active) : dm(x.active)}` : ''}\nрасчёт — если начинаете сразу` },
            h('i', { class: 'lamp', style: `background:var(--p-${live ? 'green' : 'orange'})` }), h('span', { class: 'pj', text: x.p }), h('span', { class: 'tt', text: x.t }),
            left(`${f.steps} ш.${f.stops ? ` · ◆ ${f.stops}` : ''}${f.mine ? ` · вы ${dur(f.mine)}` : ''}`)),
          h('span', { class: 'tl-b' }, holds, segs, marks.filter(m => inWin(m.d) && m.d >= T0).map(m => h('b', { class: 'tl-m ' + m.cls, style: `left:${pct(m.d)}`, title: m.tip }, m.ic)),
            label && label.length * 6 <= free && !items.some(i => i.open) ? h('span', { class: 'tl-t', style: `left:${pct(from)}`, text: label }) : null,
            off ? h('span', { class: 'tl-o', title: off.tip, text: `${off.ic === '✓' ? '✓' : '⧗'} ${clock(off.d)} →` }) : null));
      };

      const queue = (data.queue || []).map(q => Object.assign({}, q, { A: at(q.a), B: at(q.b), vis: shown(q) }));
      const inQ = queue.filter(q => inWin(q.A) && q.B > T0), sum = qs => qs.reduce((a, q) => a + q.p50, 0);
      const mine = inQ.filter(q => q.vis), hid = inQ.filter(q => !q.vis), end = queue[queue.length - 1], last = end && end.B > now ? end : null;
      const stale = now - at(data.generated) > H / 2 ? ` · расчёт на ${clock(data.generated)}` : '';
      const my = h('div', { class: 'tl-r my' }, h('span', { class: 'tl-l', title: 'все ваши действия с нижних строк одной линией, по очереди' }, h('i', { class: 'lamp', style: 'background:var(--p-orange)' }),
        h('span', { class: 'tt', text: 'Моя работа' }), left(`${mine.length} ${plural(mine.length, 'действие', 'действия', 'действий')} · ≈${dur(sum(mine))}`)),
        h('span', { class: 'tl-b' }, inQ.map(q => seg(q.A, q.B, q.vis ? 'me' : 'me hid', `${clock(q.a)}–${clock(q.b)} · ≈${q.p50} мин\n` + (q.vis ? `${q.p} · ${q.t}\n${q.name}` : 'скрыто фильтром'),
          q.vis && q.p.length * 5.6 + 8 <= room * (pos(q.B) - pos(q.A)) / 100 ? q.p : null))));

      const step = st.win === 6 ? 1 : 2, ticks = [];
      const H0 = new Date(T0); if (H0.getMinutes()) H0.setHours(H0.getHours() + 1, 0, 0, 0);       // деления — на целых часах
      for (let t = +H0; t - T0 <= W; t += step * H) ticks.push(new Date(t));
      const [n0, n1] = (D0.thresholds || {})['ночь'] || [22, 4], nights = [];
      for (let d = -1; d <= 1; d++) {
        const a = new Date(T0); a.setDate(a.getDate() + d); a.setHours(n0, 0, 0, 0);
        const b = new Date(a); b.setDate(b.getDate() + (n1 <= n0 ? 1 : 0)); b.setHours(n1, 0, 0, 0);
        if (b > T0 && inWin(a)) nights.push(h('i', { class: 'night', title: `ночь ${n0}:00–${n1}:00`, style: `left:${pct(a)};width:${(pos(b) - pos(a)).toFixed(2)}%` }));
      }
      const midnight = new Date(T0); midnight.setHours(24, 0, 0, 0);
      const key = (cls, text) => h('span', {}, h('i', { class: 'tl-k ' + cls }), text), mark = (ic, text, cls) => h('span', {}, h('b', { class: cls || '' }, ic), ' ' + text);
      const toggle = n => h('button', { class: 'tog', 'aria-pressed': String(st.win === n), title: n === 6 ? 'ближайшие 6 часов' : 'сутки вперёд', onclick: () => { st.win = n; save(); render(); } }, `${n} ч`);
      return section('time', 'Когда понадобитесь', list.length, `ваша работа за ${st.win} ч ≈${dur(sum(mine))}${hid.length ? ` (+ скрыто фильтром ${dur(sum(hid))})` : ''}${last ? ` · последнее ваше до ≈${clock(last.b)}` : ''}${stale}`, () => [
        h('div', { class: 'tl' },
          h('div', { class: 'tl-r head' }, h('span', { class: 'tl-l muted', text: 'план · что осталось' }), h('span', { class: 'tl-b' }, ticks.map(d => h('span', { class: 'tick-h', style: `left:${pct(d)}`, text: st.win === 6 ? hm(d) : hm(d).slice(0, 2) })))),
          h('div', { class: 'tl-grid', 'aria-hidden': 'true' }, nights, ticks.map(d => h('i', { class: 'gl', style: `left:${pct(d)}` })), inWin(midnight) ? h('i', { class: 'gl mid', style: `left:${pct(midnight)}` }) : null,
            h('i', { class: 'nowl', style: `left:${pct(now)}` })),
          my, list.map(line)),
        list.length ? null : h('div', { class: 'empty', text: 'Планов на шкале нет — проверьте кнопки «Рабочие / Личные».' }),
        h('div', { class: 'tl-leg' }, key('run', 'шаг идёт'), key('bg', 'ждёт фоновую задачу'), key('auto', 'следующие — агент сам'), key('after', 'после вашего ответа'), key('tail', 'может затянуться'), mark('◆', 'СТОП', 'mine'),
          key('me', 'ваша работа (≈)'), key('hold', 'ждёт, пока вы заняты'), mark('✓', 'проверка / допуск', 'end'), mark('⧗', 'позже окна', 'ext'))], null, [toggle(6), toggle(24)]);
    }

    function projList(projects, tasks) {
      const max = actMax(projects);
      const rows = projects.slice().sort((a, b) => HEALTH[a.health] - HEALTH[b.health] || sumAct(b) - sumAct(a));
      const out = [h('div', { class: 'colh r-proj' }, h('span'), h('span', { text: 'Проект ▾ здоровье' }), h('span', { text: 'Пр.' }), h('span', { text: '30 дней' }),
        h('span', { text: 'Планы' }), h('span', { text: 'Бэклог' }), h('span', { text: 'Незак.' }), h('span', { text: 'Коммит' }), h('span'))];
      for (const p of rows) {
        const open = !!st.xp[p.n], since = p.commit ? days(p.commit, D0.today) : null;
        const tag = !p.cycle ? ['без цикла', ''] : p.no_next ? ['нет следующего шага', 'warn'] : p.sig.length ? [`сигналов ${p.sig.length}`, 'warn'] : null;
        const toggle = () => { st.xp[p.n] = !open; save(); render(); };
        out.push(h('div', { class: 'row r-proj' + (open ? ' on' : ''), tabindex: 0, 'aria-expanded': String(open), 'data-proj': p.n,
          title: `${stageTxt(p)} · цикл: ${phaseTxt(p)}\n${HEALTH_TXT[p.health]}${p.health_why.length ? ': ' + p.health_why.join('; ') : ''}`,
          onclick: toggle, onkeydown: e => { if (e.key === 'Enter') toggle(); } },
          h('span', { class: 'cd' }, h('span', { class: 'chev' + (open ? '' : ' r') }, icon('chev')), dot(p.health, HEALTH_TXT[p.health])),
          h('span', { class: 'tt' }, p.n, tag ? h('span', { class: 'tag ' + tag[1], text: ' ' + tag[0] }) : null),
          h('span', { class: 'prof', text: p.prof || '·', title: p.prof ? 'профиль ' + p.prof : 'цикл не подключён' }),
          activity(p, max, 96),
          h('span', { class: 'num', text: p.plans ? '▮'.repeat(Math.min(p.plans, 5)) + (p.plans > 5 ? '+' : '') : '–', title: `открытых планов: ${p.plans}` }),
          h('span', { class: 'num', text: p.backlog ? String(p.backlog) + (p.backlog_stale ? ` (${p.backlog_stale})` : '') : '–', title: `строк бэклога ${p.backlog}, устарело ${p.backlog_stale}` }),
          h('span', { class: 'num muted', text: p.dirty == null ? '·' : p.dirty ? `✱${p.dirty}` : '–', title: p.dirty == null ? 'нет git' : `незакоммичено файлов: ${p.dirty}` }),
          h('span', { class: 'muted', style: 'font-size:11px', text: since == null ? (p.git ? '–' : 'нет git') : since === 0 ? 'сегодня' : `${since} дн. назад` }),
          p.workspace ? h('button', { class: 'ib', title: 'Открыть окно проекта', 'aria-label': 'Открыть окно проекта',
            onclick: e => { e.stopPropagation(); host.openWindow && host.openWindow(p.workspace); } }, icon('win')) : h('span')));
        if (open) out.push(projDetails(p, tasks));
      }
      out.push(h('div', { class: 'tail' }, dot('red', ''), ' просрочка или срочный сигнал · ', dot('yellow', ''), ' ждёт, стоит или срок скоро · ',
        dot('green', ''), ' идёт · ', dot('grey', ''), ' спит 30 дней · ✱ незакоммичено · ', icon('win'), ' своё окно VS Code'));
      return out;
    }

    function projDetails(p, tasks) {
      const mine = tasks.filter(x => x.p === p.n && x.st !== 'бэклог').sort((a, b) => prRank(a.pr) - prRank(b.pr));
      const convs = p.conveyors || (p.conveyor ? [p.conveyor] : []);
      const cmds = (p.commands || []).slice();
      const lead = mine.find(x => x.id === p.now.task) || mine[0];
      const phOf = x => p.phase && p.phase.task === x.id ? p.phase.i : nextPhase(x);
      return h('div', { class: 'det' },
        h('div', { class: 'muted', text: `Этап: ${stageTxt(p)} · цикл: ${phaseTxt(p)}` +
          (p.health_why.length ? ' · цвет: ' + p.health_why.join('; ') : '') }),
        p.sig.map(s => h('div', {}, h('span', { class: 'why ' + (s.уровень === 'crit' ? 'crit' : 'sig'), text: 'сигнал · ' }), s.текст)),
        mine.length ? [h('div', { class: 'dh', text: 'ПЛАНЫ' }), mine.map(x => h('div', Object.assign({ class: 'dr' }, rowOpen(x.file)),
          h('span', { class: 'ic ' + (nextIc(x) || 'none') }, icon(nextIc(x) || 'none')),
          h('span', { class: 'tt', text: x.t }), strip(PHASES, phOf(x), { stop: !!nextOf(x).stop }),
          h('span', { class: 'nw ' + (nextIc(x) || 'exec'),
            text: `${nextTxt(x)} · ${x.step ? x.step.join('/') : ''} · ${x.pr}` })))] : null,
        convs.length ? [h('div', { class: 'dh', text: 'КОНВЕЙЕРЫ' }), convs.map(c => h('div', { class: 'dr' }, h('span', { class: 'muted', text: '⟳' }),
          h('span', { class: 'tt', text: `период ${c.period} · ${c.text}` }), strip(c.steps, c.cur, { done: c.done, small: true }), h('span', { class: 'muted', text: c.detail })))] : null,
        h('div', { class: 'links' },
          p.files.claude ? h('a', { tabindex: 0, onclick: () => host.open(p.files.claude) }, 'CLAUDE.md') : null,
          p.files.backlog ? h('a', { tabindex: 0, onclick: () => host.open(p.files.backlog) }, 'Бэклог') : null,
          lead && taskCmd(lead, p) ? h('button', { class: 'btn', title: taskCmd(lead, p).prompt + '\n— терминал в папке проекта', onclick: () => runIn(taskCmd(lead, p), p) },
            icon('term'), taskCmd(lead, p).title.split(':')[0]) : null,
          cmds.map(c => h('button', { class: 'btn', title: `${c.prompt}\n— терминал в папке проекта`, onclick: () => runIn(c, p) }, icon('term'), c.title)),
          p.workspace ? h('button', { class: 'btn', title: p.workspace, onclick: () => host.openWindow && host.openWindow(p.workspace) }, icon('win'), 'Окно проекта') : null));
    }

    function backlog(bl) {
      if (st.debtP) {   // выбран проект в диаграмме долга
        const name = st.debtP, rows = bl.filter(x => x.p === name && x.debt)
          .sort((a, b) => (b.debt.overdue - a.debt.overdue) || (b.debt.weight - a.debt.weight) || a.debt.due.localeCompare(b.debt.due));
        return [h('div', { class: 'selbar debtsel' }, h('span', { class: 'muted', text: `Долг проекта ${name}: строк ${rows.length} — сначала просроченные и дорогие` }),
          h('button', { class: 'btn', onclick: () => { st.debtP = null; save(); render(); } }, 'Весь бэклог')),
          rows.length ? rows.map(x => blItem(x, false)) : h('div', { class: 'empty', text: 'Строк с долгом нет при текущем фильтре (долг плана — в полосах).' })];
      }
      if (!bl.length) return h('div', { class: 'empty', text: 'Бэклог пуст.' });
      const out = [];
      const stale = bl.filter(x => x.reasons.some(r => r.kind === 'stale'));
      if (stale.length) {
        out.push(h('div', { class: 'grp', text: 'Устарели — решить на недельном обзоре' }));
        for (const x of stale) out.push(blItem(x, true));
      }
      const by = new Map(); for (const x of bl) { if (!by.has(x.p)) by.set(x.p, []); by.get(x.p).push(x); }
      const maxN = Math.max(...[...by.values()].map(v => v.length));
      out.push(h('div', { class: 'grp', text: 'По проектам' }));
      for (const [name, items] of [...by.entries()].sort((a, b) => b[1].length - a[1].length)) {
        const open = !!st.xb[name], s = items.filter(x => x.reasons.some(r => r.kind === 'stale')).length;
        const toggle = () => { st.xb[name] = !open; save(); render(); };
        out.push(h('div', { class: 'row r-bl', tabindex: 0, 'aria-expanded': String(open), onclick: toggle, onkeydown: e => { if (e.key === 'Enter') toggle(); } },
          h('span', { class: 'tt', text: name }),
          h('span', { class: 'track', style: 'flex:none;width:120px' },
            h('span', { class: 'fill', style: `width:${(100 * items.length / maxN).toFixed(1)}%;background:var(--p-grey)` }),
            s ? h('span', { class: 'fill stale', style: `width:${(100 * s / maxN).toFixed(1)}%` }) : null),
          h('span', { class: 'num muted', text: `${items.length}${s ? ` · устарело ${s}` : ''} · ` +
            ['P1', 'P2', 'P3'].map(k => [k, items.filter(x => x.pr === k).length]).filter(([, n]) => n).map(([k, n]) => `${k} ${n}`).join(', ') }), h('span')));
        if (open) for (const x of items) out.push(blItem(x, false));
      }
      return out;
    }
    function blItem(x, withProj) {
      const k = x.reasons.length ? (primary(x) || x.reasons[0]).kind : 'none';
      return h('div', Object.assign({ class: 'row r-bli', title: `${x.t}\n${x.note || ''}\nсоздана ${x.moved || '?'}` }, rowOpen(x.file)),
        h('span', { class: 'ic ' + k }, icon(k)), h('span', { class: 'tt', text: (withProj ? x.p + ' · ' : '') + x.t }),
        h('span', { class: 'chips' }, x.debt ? chip('debt' + (x.debt.overdue ? ' crit' : ''), 'долг ' + x.debt.price,
          `технический долг цены «${x.debt.price}»: вылезет ${dm(x.debt.due)}${x.debt.event ? ' — ' + x.debt.event : ''}${x.debt.overdue ? ' · просрочен' : ''}${x.debt.dup ? ' · уже в плане' : ''}`) : null,
          x.due ? chip(x.due < D0.today ? 'crit' : 'st', 'срок ' + dm(x.due)) : null, x.age != null ? chip('st', `${x.age} дн.`) : null), prB(x.pr));
    }

    function errorsLine(errs) {
      if (!errs.length) return h('div', { class: 'err', text: 'Ошибок в данных нет.' });
      const by = {}; for (const e of errs) by[e.kind] = (by[e.kind] || 0) + 1;
      const txt = Object.entries(by).map(([k, n]) => `${k} ${n}`).join(' · ');
      return h('div', { class: 'err' },
        h('button', { 'aria-expanded': String(st.err), onclick: () => { st.err = !st.err; save(); render(); } },
          `${st.err ? '▾' : '▸'} Ошибки данных: ${txt}`),
        st.err ? h('ul', {}, errs.map(e => h('li', {}, h('a', { tabindex: 0, onclick: () => host.open(e.file) }, `${e.p}: ${e.text}`),
          h('span', { class: 'muted', text: ` — ${e.kind}` })))) : null);
    }

    // Блок «Серверы» — в ряду шкал: порты из настройки cycleWelcome.servers и свободные диск и ОЗУ этой машины.
    // Данные добавляет вкладка (источники.js); список пуст — вкладка блок не передаёт.
    function servers(src, now) {
      const list = src.list || [];
      const state = s => s.open === true ? 'ok' : s.open === false ? 'crit' : 'unknown';
      const level = list.some(s => state(s) === 'crit') ? 'crit' : 'ok';
      const row = h('div', { class: 'meter srcs lv-' + level }, h('span', { class: 'm-t' }, dot(level, level), ' Серверы'));
      row.append(h('span', { class: 'seg ' + level }, list.map(s => h('span', { class: 'src',
        title: `${s.name}${s.purpose ? ' — ' + s.purpose : ''}\n${s.host}:${s.port}\n` +
          (s.open == null ? 'не проверялся' : s.open ? `порт открыт${s.ms != null ? `, ${s.ms} мс` : ''}` : 'порт закрыт') },
        dot(state(s), state(s)), s.name))));
      const gbTxt = v => String(Math.round(v * 10) / 10).replace('.', ',');
      if (src.disk) row.append(h('span', { class: 'seg', title: 'свободно на диске с папкой проектов' }, h('span', { class: 'm-k', text: 'Диск' }),
        `${gbTxt(src.disk.free_gb)} из ${gbTxt(src.disk.total_gb)} ГБ`));
      if (src.ram) row.append(h('span', { class: 'seg', title: 'свободная оперативная память этой машины' }, h('span', { class: 'm-k', text: 'ОЗУ' }),
        `${gbTxt(src.ram.free_gb)} из ${gbTxt(src.ram.total_gb)} ГБ`));
      row.append(h('span', { class: 'm-gap' }));
      if (src.checked) {
        const min = Math.round((now - new Date(src.checked)) / 60000);
        row.append(h('span', { class: 'muted', style: 'font-size:11px;margin-left:6px',
          text: `проверено ${String(src.checked).slice(11, 16)}` + (min >= 0 && min < 1440 ? ` · ${min < 1 ? 'только что' : min + ' мин назад'}` : '') }));
      }
      if (host.checkSources) row.append(h('button', { class: 'btn', title: 'Проверить порты сейчас', onclick: () => host.checkSources() }, icon('refresh'), 'Проверить'));
      return row;
    }

    render();
    if (host.reload) host.reload(save);
    return { update(d) { D0 = d; render(); }, render };
  }

  // Строка PowerShell: кавычки одинарные и типографские ‘ ’ ‚ ‛ удваиваются — PowerShell считает их такими же (правило команды.js)
  const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
  function resumeCmd(s) {
    if (!UUID.test(String(s.sid))) return null;
    const resume = 'claude --resume ' + s.sid, dir = String(s.cwd || '').replace(/[\x00-\x1f\x7f-\x9f]/g, '').replace(/['‘’‚‛]/g, m => m + m);
    return dir ? `Set-Location -LiteralPath '${dir}'; if ($?) { ${resume} }` : resume;
  }

  // ── хост браузера: файлы — в VS Code по ссылке vscode://file, команды — в буфер обмена ────────────────────
  function browserHost() {
    const KEY = 'pult-state';
    function toast(text) {
      const t = document.createElement('div'); t.className = 'toast'; t.textContent = text;
      (document.querySelector('.pult') || document.body).append(t); setTimeout(() => t.remove(), 2500);
    }
    function copy(text) {
      const done = () => toast('Скопировано: ' + text);
      const fallback = () => {
        const a = document.createElement('textarea'); a.value = text; document.body.append(a); a.select();
        try { document.execCommand('copy'); done(); } catch (e) { toast(text); }
        a.remove();
      };
      try { navigator.clipboard.writeText(text).then(done, fallback); } catch (e) { fallback(); }
    }
    const AUTO = 'pult-auto', MINUTE = 60000;
    // файл на диске пересобирают вкладка и сборщик; страница file:// прочитать его сама не может, только перезагрузиться
    function reload(save) {
      const loaded = this.now();
      let typed = -Infinity;      // курсор в фильтре сам по себе не мешает — мешает недавний ввод
      document.addEventListener('input', () => { typed = this.now(); });
      const busy = () => this.now() - typed < MINUTE || !getSelection().isCollapsed;
      const go = () => {
        if (document.visibilityState !== 'visible' || busy()) return;
        save();
        try { sessionStorage.setItem(AUTO, '1'); } catch (e) { return; }     // без памяти вкладки обновление сбросило бы выбор
        location.reload();
      };
      setInterval(go, MINUTE);
      document.addEventListener('visibilitychange', () => { if (this.now() - loaded >= MINUTE) go(); });
    }
    return {
      reload,
      resumed: () => { try { const auto = sessionStorage.getItem(AUTO) === '1'; sessionStorage.removeItem(AUTO); return auto; } catch (e) { return false; } },
      open: p => { location.href = 'vscode://file/' + encodeURI(String(p).replace(/\\/g, '/')); },
      run: cmd => copy(cmd.prompt),
      // из браузера терминал не открыть — команда в буфер; папка нужна: claude --resume ищет сессию по ней
      openSession: s => { const c = resumeCmd(s); if (c) copy(c); },
      openWindow: p => { location.href = 'vscode://file/' + encodeURI(String(p).replace(/\\/g, '/')); },
      pickWindow: ws => toast('Окна: ' + ws.map(w => w.label).join(' · ')),
      copy,
      getState: () => { try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { return null; } },
      setState: s => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) { /* без памяти — не беда */ } },
      now: () => new Date(),
    };
  }

  // _test — чистые функции для тестов (node); на странице не используются
  global.Pult = { mount, browserHost, _test: { taskCmd, nextKey, nextOf, startState, clockAt, dur, ranges, resumeCmd } };
})(typeof window !== 'undefined' ? window : globalThis);
