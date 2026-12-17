// Тесты дерева панели «Сессии». Запуск: node --test
const test = require('node:test');
const assert = require('node:assert');
const { дерево, отбор, контекст, цвет, когда, подпись, значокПлана } = require('../панель-сессий.js');

const СЕЙЧАС = new Date('2026-12-09T12:00:00');
const ПАНЕЛЬ = 'Мой Проект/2026-12-09-panel';
const ПУЛЬТ = 'Мой Проект/2026-12-01-monitor';
const ОБЗОР = 'Обзор/2026-12-05-vypusk';

const сессия = (id, конец, extra = {}) => ({ id, обвязка: 'claude', проект: 'Мой Проект', cwd: 'd:/Проекты/Мой Проект',
  планы: [], заголовок: `Сессия ${id}`, промт: `промт ${id}`, начало: конец, конец, ctx: null, вид: 'обычная',
  состояние: 'закончена', ...extra });

function данные(сессии, ext = {}) {
  return { версия: 1, собрано: '2026-12-09T12:00:00', ошибки: [], планы: {
    [ПАНЕЛЬ]: { проект: 'Мой Проект', план: '2026-12-09-panel', заголовок: 'Панель Сессии', статус: 'в работе', next: null },
    [ПУЛЬТ]: { проект: 'Мой Проект', план: '2026-12-01-monitor', заголовок: 'Пульт: вкладка', статус: 'ждёт вас', next: 'verify' },
    [ОБЗОР]: { проект: 'Обзор', план: '2026-12-05-vypusk', заголовок: 'Итоги месяца', статус: 'утверждён', next: null },
  }, сессии, ...ext };
}

const пл = (ключ, роль = 'выполнение') => [{ ключ, роль }];

// Три сессии плана «Панель Сессии», одна — плана пульта, одна без плана, «Обзор» — одна сессия, служебная, прочее.
function набор() {
  return данные([
    сессия('a1', '2026-12-09T09:00:00', { планы: пл(ПАНЕЛЬ, 'план'), ctx: { токены: 50000, время: '2026-12-09T09:00:00', модель: 'm' } }),
    сессия('a2', '2026-12-09T11:00:00', { планы: пл(ПАНЕЛЬ), состояние: 'идёт', ctx: { токены: 186000, время: '2026-12-09T11:50:00',
      модель: 'claude-opus-5-5', цена_кэш: 0.28, цена_без_кэша: 3.49 } }),
    сессия('a3', '2026-12-09T10:00:00', { планы: пл(ПАНЕЛЬ, 'проверка'), обвязка: 'codex' }),
    сессия('b1', '2026-12-08T10:00:00', { планы: пл(ПУЛЬТ), ctx: { токены: 260000, время: '2026-12-08T10:00:00', модель: 'm',
      цена_кэш: 0.5, цена_без_кэша: 4.1 } }),
    сессия('c1', '2026-12-07T10:00:00', { заголовок: null, промт: 'Сделай что-нибудь про обзора '.repeat(4) }),
    сессия('t1', '2026-12-09T11:30:00', { вид: 'служебная', заголовок: 'Ночной разбор', планы: пл(ПАНЕЛЬ) }),
    сессия('o1', '2026-12-09T08:00:00', { проект: 'Обзор', планы: пл(ОБЗОР), обвязка: 'opencode' }),
    сессия('x1', '2026-12-09T11:59:00', { проект: null, cwd: 'c:/tmp', заголовок: 'Вне проектов' }),
  ]);
}

const найти = (nodes, id) => { for (const n of nodes) { if (n.id === id) return n; const r = найти(n.children, id); if (r) return r; } };
const все = nodes => nodes.flatMap(n => [n, ...все(n.children)]);

test('контекст строкой и пороги цвета на границах', () => {
  assert.deepStrictEqual([186000, 1499, 999, 0, null, undefined].map(контекст), ['186k', '1k', '<1k', '0k', '', '']);
  assert.deepStrictEqual([99999, 100000, 249999, 250000, null].map(цвет),
    [null, 'charts.yellow', 'charts.yellow', 'charts.red', null]);
  assert.strictEqual(когда('2026-12-09T10:20:00'), '09.12 10:20');
});

test('проекты по последней активности, «прочее» последним', () => {
  const t = дерево(набор(), { сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t.map(n => n.label), ['Мой Проект', 'Обзор', 'прочее']);
  assert.deepStrictEqual(t.map(n => n.icon.id), ['folder', 'folder', 'folder-library']);
});

test('внутри проекта: планы по активности, затем «без плана», затем «служебные» свёрнутым', () => {
  const ц = дерево(набор(), { сейчас: СЕЙЧАС })[0];
  assert.deepStrictEqual(ц.children.map(n => n.label), ['Панель Сессии', 'Пульт: вкладка', 'без плана', 'служебные']);
  const служ = ц.children[3];
  assert.strictEqual(служ.collapsed, 'collapsed');
  assert.strictEqual(служ.icon.id, 'gear');
  assert.deepStrictEqual(служ.children.map(n => n.label), ['Ночной разбор']);
  assert.strictEqual(ц.children[2].icon.id, 'list-unordered');
});

test('план с тремя сессиями — узел с детьми по убыванию конца, развёрнут при идущей', () => {
  const п = дерево(набор(), { сейчас: СЕЙЧАС })[0].children[0];
  assert.strictEqual(п.icon.id, 'play-circle');
  assert.strictEqual(п.collapsed, 'expanded');
  assert.strictEqual(п.description, '3 сессии · 186k');
  assert.strictEqual(п.сессия, undefined);
  assert.deepStrictEqual(п.children.map(n => n.сессия.id), ['a2', 'a3', 'a1']);
  const [a2, a3, a1] = п.children;
  assert.strictEqual(a2.description, '09.12 11:00 · CC · выполнение · 186k');
  assert.deepStrictEqual(a2.icon, { id: 'sync~spin', color: 'charts.yellow' });
  assert.strictEqual(a3.description, '09.12 10:00 · CX · проверка');
  assert.deepStrictEqual(a3.icon, { id: 'check', color: null });
  assert.strictEqual(a1.description, '09.12 09:00 · CC · план · 50k');
  assert.match(a2.tooltip, /Claude Code/);
  assert.match(a2.tooltip, /кэш жив, первое сообщение ≈ \$0\.28/);
  assert.match(a2.tooltip, /claude-opus-5-5/);
  assert.match(a1.tooltip, /кэш истёк/);
  assert.doesNotMatch(a1.tooltip, /≈/);   // цен нет — без строки цены
});

test('план без идущих сессий свёрнут', () => {
  const д = набор();
  д.сессии.find(s => s.id === 'a2').состояние = 'закончена';
  assert.strictEqual(дерево(д, { сейчас: СЕЙЧАС })[0].children[0].collapsed, 'collapsed');
});

test('план с одной сессией — одна строка: значок этапа плана, данные сессии, открывает сессию', () => {
  const п = дерево(набор(), { сейчас: СЕЙЧАС })[0].children[1];
  assert.strictEqual(п.label, 'Пульт: вкладка');
  assert.strictEqual(п.icon.id, 'beaker');   // next verify поверх статуса «ждёт вас»
  assert.strictEqual(п.collapsed, 'none');
  assert.deepStrictEqual(п.children, []);
  assert.deepStrictEqual(п.сессия, { id: 'b1', обвязка: 'claude', cwd: 'd:/Проекты/Мой Проект', состояние: 'закончена' });
  assert.strictEqual(п.description, '08.12 10:00 · CC · выполнение · 260k');
  assert.match(п.tooltip, /кэш истёк, первое сообщение ≈ \$4\.10/);
  const ofr = дерево(набор(), { сейчас: СЕЙЧАС })[1].children[0];
  assert.strictEqual(ofr.icon.id, 'circle-outline');
  assert.strictEqual(ofr.description, '09.12 08:00 · OC · выполнение');
  assert.match(ofr.tooltip, /OpenCode/);
});

test('подпись: заголовок, иначе начало промта до 60 знаков, иначе id[:8]; «без плана» — без роли', () => {
  const без = дерево(набор(), { сейчас: СЕЙЧАС })[0].children[2];
  const c1 = без.children[0];
  assert.strictEqual(c1.label.length, 61);
  assert.ok(c1.label.endsWith('…'));
  assert.strictEqual(c1.description, '07.12 10:00 · CC');
  assert.strictEqual(подпись({ id: '12345678-aaaa', заголовок: null, промт: null }), '12345678');
});

test('значки этапа плана: next поверх статуса', () => {
  assert.deepStrictEqual(['verify', 'close', 'admit', 'wait'].map(next => значокПлана({ статус: 'в работе', next })),
    ['beaker', 'pass', 'shield', 'person']);
  assert.deepStrictEqual(['черновик', 'утверждён', 'в работе', 'ждёт вас', 'отложен', 'закрыт']
    .map(статус => значокПлана({ статус, next: null })),
  ['edit', 'circle-outline', 'play-circle', 'person', 'debug-pause', 'pass-filled']);
});

test('цвет контекста у закончившейся сессии — на значке', () => {
  const д = данные([сессия('r', '2026-12-09T10:00:00', { ctx: { токены: 250000 } }), сессия('y', '2026-12-09T09:00:00', { ctx: { токены: 99999 } })]);
  const без = дерево(д, { сейчас: СЕЙЧАС })[0].children[0];
  assert.deepStrictEqual(без.children.map(n => n.icon), [{ id: 'check', color: 'charts.red' }, { id: 'check', color: null }]);
});

test('сессия под двумя планами — под каждым, id узлов уникальны', () => {
  const д = набор();
  д.сессии.find(s => s.id === 'b1').планы = [{ ключ: ПУЛЬТ, роль: 'выполнение' }, { ключ: ПАНЕЛЬ, роль: 'проверка' }];
  const t = дерево(д, { сейчас: СЕЙЧАС });
  const ids = все(t).map(n => n.id);
  assert.strictEqual(new Set(ids).size, ids.length);
  const панель = t[0].children.find(n => n.label === 'Панель Сессии');
  const b1 = панель.children.find(n => n.сессия.id === 'b1');
  assert.match(b1.description, /проверка/);
  assert.strictEqual(t[0].children.find(n => n.label === 'Пульт: вкладка').сессия.id, 'b1');
});

test('незакрытые: сессии открытых планов и идущие, закрытый план и «без плана» уходят вместе с пустыми ветками', () => {
  const д = набор();
  д.планы[ПУЛЬТ].статус = 'закрыт';
  д.планы[ОБЗОР].статус = 'отложен';
  const t = дерево(д, { незакрытые: true, сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t.map(n => n.label), ['Мой Проект', 'Обзор']);                    // «прочее» (без плана) ушло
  assert.deepStrictEqual(t[0].children.map(n => n.label), ['Панель Сессии', 'служебные']);
  assert.deepStrictEqual(t[0].children[0].children.map(n => n.сессия.id), ['a2', 'a3', 'a1']);  // все сессии плана в работе
  assert.strictEqual(t[1].children[0].label, 'Итоги месяца');                       // отложенный план остаётся
  // идущая работа остаётся и под закрытым планом, и без плана
  д.сессии.find(s => s.id === 'b1').состояние = 'фон';
  д.сессии.find(s => s.id === 'c1').состояние = 'идёт';
  const т2 = дерево(д, { незакрытые: true, сейчас: СЕЙЧАС });
  assert.deepStrictEqual(т2[0].children.map(n => n.label), ['Панель Сессии', 'Пульт: вкладка', 'без плана', 'служебные']);
  // план без статуса или неизвестный ключ — не открыт
  const д3 = набор();
  д3.сессии = [сессия('z', '2026-12-09T10:00:00', { планы: пл('нет/такого') })];
  assert.deepStrictEqual(дерево(д3, { незакрытые: true, сейчас: СЕЙЧАС }).map(n => n.id), ['ничего']);
});

test('поиск «сесс» находит план «Панель Сессии» со всеми его сессиями', () => {
  const д = набор();
  for (const s of д.сессии) if (s.планы.length) s.заголовок = `Без совпадений ${s.id}`;
  const t = дерево(д, { поиск: 'сесс', сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t.map(n => n.label), ['Мой Проект']);
  assert.deepStrictEqual(t[0].children.map(n => n.label), ['Панель Сессии', 'служебные']);
  assert.deepStrictEqual(t[0].children[0].children.map(n => n.сессия.id), ['a2', 'a3', 'a1']);
  assert.strictEqual(t[0].children[0].collapsed, 'expanded');
  assert.strictEqual(t[0].collapsed, 'expanded');
});

test('поиск по заголовку сессии оставляет её проект и план, регистр не важен', () => {
  const t = дерево(набор(), { поиск: 'СЕССИЯ B1', сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t.map(n => n.label), ['Мой Проект']);
  assert.deepStrictEqual(t[0].children.map(n => n.label), ['Пульт: вкладка']);
  assert.strictEqual(t[0].children[0].сессия.id, 'b1');
  const п = дерево(набор(), { поиск: 'вне проектов', сейчас: СЕЙЧАС });
  assert.deepStrictEqual(п.map(n => n.label), ['прочее']);
});

test('совпадение только в промте, имени проекта или фолбэк-подписи — не находит', () => {
  for (const q of ['промт a1', 'Обзор', 'Мой Проект', 'Сделай что-нибудь'])
    assert.deepStrictEqual(дерево(набор(), { поиск: q, сейчас: СЕЙЧАС }).map(n => n.id), ['ничего'], q);
});

test('оба фильтра вместе', () => {
  const д = набор();
  д.планы[ПУЛЬТ].статус = 'закрыт';
  const t = дерево(д, { поиск: 'панель', незакрытые: true, сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t[0].children.map(n => n.label), ['Панель Сессии', 'служебные']);
  assert.deepStrictEqual(t[0].children[0].children.map(n => n.сессия.id), ['a2', 'a3', 'a1']);
  assert.deepStrictEqual(дерево(д, { поиск: 'пульт', незакрытые: true }).map(n => n.label), ['ничего не найдено']);
});

test('отбор: совпал один из двух планов — сессия только под ним', () => {
  const д = данные([сессия('m', '2026-12-09T10:00:00', { заголовок: 'x', планы: [{ ключ: ПУЛЬТ }, { ключ: ПАНЕЛЬ }] })]);
  assert.deepStrictEqual(отбор(д, { поиск: 'пульт' }).сессии[0].планы, [{ ключ: ПУЛЬТ }]);
});

test('сессия без ctx и без полей планы/заголовок — дерево строится', () => {
  const д = данные([{ id: 'z9z9z9z9-1', обвязка: 'opencode', проект: 'AI', конец: '2026-12-09T10:00:00', состояние: 'неизвестно' }]);
  const t = дерево(д, { сейчас: СЕЙЧАС });
  const s = t[0].children[0].children[0];
  assert.strictEqual(s.label, 'z9z9z9z9');
  assert.strictEqual(s.description, '09.12 10:00 · OC');
  assert.deepStrictEqual(s.icon, { id: 'question', color: null });
  assert.doesNotMatch(s.tooltip, /Контекст|кэш/);
});

test('пустые данные, null, другая версия, не объект — узел, а не падение', () => {
  assert.deepStrictEqual(дерево({ версия: 1, сессии: [], планы: {} }).map(n => [n.id, n.label]), [['пусто', 'сессий нет']]);
  for (const д of [null, undefined, 'строка', [], { версия: 2, сессии: [] }, {}]) {
    const t = дерево(д);
    assert.strictEqual(t.length, 1);
    assert.strictEqual(t[0].id, 'нет-данных');
    assert.strictEqual(t[0].label, 'данные ещё не собраны — обновить');
    assert.deepStrictEqual(t[0].icon, { id: 'info', color: null });
  }
});

test('ошибки сборки — узел-предупреждение первым, текст в подсказке', () => {
  const t = дерево({ ...набор(), ошибки: ['база OpenCode не прочитана: locked', 'база Codex: нет'] });
  assert.strictEqual(t[0].id, 'ошибки');
  assert.strictEqual(t[0].icon.id, 'warning');
  assert.match(t[0].tooltip, /OpenCode не прочитана/);
  assert.match(t[0].tooltip, /Codex/);
  assert.strictEqual(t[1].label, 'Мой Проект');
  const пусто = дерево({ версия: 1, сессии: [], планы: {}, ошибки: ['сбой'] });
  assert.deepStrictEqual(пусто.map(n => n.id), ['ошибки', 'пусто']);
});

test('план, которого нет в словаре планов, — подпись ключом, дерево не падает', () => {
  const д = данные([сессия('q', '2026-12-09T10:00:00', { планы: [{ ключ: 'Мой Проект/нет-такого', роль: 'план' }] })]);
  const п = дерево(д, { сейчас: СЕЙЧАС })[0].children[0];
  assert.strictEqual(п.label, 'Мой Проект/нет-такого');
  assert.strictEqual(п.icon.id, 'circle-small');
});

test('план с одной сессией: идущая — значок состояния, закончившаяся — этап плана с цветом контекста', () => {
  const ц = дерево(набор(), { сейчас: СЕЙЧАС })[0];
  assert.deepStrictEqual(ц.children[1].icon, { id: 'beaker', color: 'charts.red' });          // пульт: verify, 260k
  const идущая = данные([сессия('z1', '2026-12-09T11:00:00', { планы: пл(ОБЗОР), проект: 'Обзор', состояние: 'фон' })]);
  assert.deepStrictEqual(дерево(идущая, { сейчас: СЕЙЧАС })[0].children[0].icon, { id: 'watch', color: null });
});

test('узел сессии несёт состояние — команда не откроет идущую второй раз (verify: GPT, GLM)', () => {
  const t = дерево(набор(), { сейчас: СЕЙЧАС });
  const a2 = все(t).find(n => n.сессия && n.сессия.id === 'a2');
  assert.strictEqual(a2.сессия.состояние, 'идёт');
});

test('проект «прочее» и сессия без проекта — разные узлы с разными id, все id дерева единственны', () => {
  const д = данные([
    сессия('r1', '2026-12-09T10:00:00', { проект: 'прочее', cwd: 'd:/Проекты/прочее' }),
    сессия('x1', '2026-12-09T11:00:00', { проект: null, cwd: 'c:/tmp' }),
  ]);
  const t = дерево(д, { сейчас: СЕЙЧАС });
  assert.deepStrictEqual(t.map(n => n.label), ['прочее', 'прочее']);
  assert.notStrictEqual(t[0].id, t[1].id);
  const ids = все(t).map(n => n.id);
  assert.strictEqual(new Set(ids).size, ids.length, ids.join(', '));
});
