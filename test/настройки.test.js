// Тесты настроек вкладки: папка проектов и демо, Python, настройки монитора, серверы, свои ссылки. Запуск: node --test
const test = require('node:test');
const assert = require('node:assert');
const path = require('path');
const н = require('../настройки.js');

const из = cfg => k => cfg[k];
const абс = path.resolve('/проекты');
const ext = path.resolve('/расширение');

test('без настроек: монитор на демо из папки расширения, своих ссылок нет', () => {
  assert.deepStrictEqual(н.корень(из({}), ext), { путь: path.join(ext, 'demo'), демо: true });
  assert.deepStrictEqual(н.корень(из({ projectsRoot: '   ' }), ext), { путь: path.join(ext, 'demo'), демо: true });
  assert.deepStrictEqual(н.своиСсылки(из({})), []);
});

test('своя папка проектов — не демо', () => {
  assert.deepStrictEqual(н.корень(из({ projectsRoot: абс }), ext), { путь: абс, демо: false });
});

test('python по ОС и из настройки', () => {
  assert.strictEqual(н.python(из({}), 'win32'), 'python');
  assert.strictEqual(н.python(из({}), 'darwin'), 'python3');
  assert.strictEqual(н.python(из({}), 'linux'), 'python3');
  assert.strictEqual(н.python(из({ pythonPath: ' /opt/py/bin/python3.12 ' }), 'linux'), '/opt/py/bin/python3.12');
});

test('настройки монитора: демо — без них; своя папка — только корректные значения', () => {
  assert.strictEqual(н.конфигМонитора(из({ p1Limit: 9 }), true), null);
  const c = н.конфигМонитора(из({
    personalProjects: ['Дом', '', 5], hiddenProjects: ['Архив'], p1Limit: 3,
    thresholds: { в_работе_дней: 10, срок_скоро_дней: -1, чужое: 4 },
    pipelines: { 'Закрытие': { папка: 'Периоды', этапы: [['сбор', 'Источники/*']] } },
  }), false);
  assert.deepStrictEqual(c, { личные: ['Дом'], не_показывать: ['Архив'], лимит_P1: 3, в_работе_дней: 10,
    конвейеры: { 'Закрытие': { папка: 'Периоды', этапы: [['сбор', 'Источники/*']] } } });
  assert.deepStrictEqual(н.конфигМонитора(из({ p1Limit: 0, pipelines: [] }), false), { личные: [], не_показывать: [] });
});

test('серверы: неполные записи и плохие порты пропускаются', () => {
  const s = н.серверы(из({ servers: [
    { name: 'База', host: '10.0.0.5', port: 5432, purpose: 'учёт' }, { name: 'Без порта', host: 'h' },
    { name: 'Порт 0', host: 'h', port: 0 }, { host: 'h', port: 80 }, null, { name: 'Строкой', host: 'h', port: '8080' }] }));
  assert.deepStrictEqual(s, [{ name: 'База', host: '10.0.0.5', port: 5432, purpose: 'учёт' },
    { name: 'Строкой', host: 'h', port: 8080, purpose: '' }]);
  assert.deepStrictEqual(н.серверы(из({})), []);
});

test('свои ссылки: абсолютный путь как есть, относительный — от папки проектов', () => {
  const p = path.resolve('/где-то/README.md');
  const r = н.своиСсылки(из({ projectsRoot: абс, links: [{ title: 'README плагина', path: p }, { title: 'План', path: 'план.md' }] }));
  assert.deepStrictEqual(r, [{ title: 'README плагина', путь: p }, { title: 'План', путь: path.join(абс, 'план.md') }]);
});

test('свои ссылки: без названия, без пути или относительные без папки проектов — пропускаются', () => {
  const links = [{ title: '', path: '/a.md' }, { title: 'Б' }, { title: 'В', path: 'в.md' }, 'строка', null, { title: 'Г', path: path.resolve('/г.md') }];
  assert.deepStrictEqual(н.своиСсылки(из({ links })), [{ title: 'Г', путь: path.resolve('/г.md') }]);
  assert.deepStrictEqual(н.своиСсылки(из({ links: 'не список' })), []);
});

test('свои общие кнопки: абсолютный путь как есть, относительный — от папки проектов, пусто — встроенные', () => {
  const p = path.resolve('/где-то/кнопки.json');
  assert.strictEqual(н.файлКоманд(из({ commandsFile: p })), p);
  assert.strictEqual(н.файлКоманд(из({ commandsFile: 'кнопки.json', projectsRoot: абс })), path.join(абс, 'кнопки.json'));
  assert.strictEqual(н.файлКоманд(из({ commandsFile: 'кнопки.json' })), '');
  assert.strictEqual(н.файлКоманд(из({})), '');
});

test('плитка сервера: путь к файлу состояния — в настройки монитора; пусто — плитки нет', () => {
  assert.deepStrictEqual(н.конфигМонитора(из({ serverStatusFile: ' сервер/состояние.json ' }), false).сервер, { файл: 'сервер/состояние.json' });
  assert.strictEqual(н.конфигМонитора(из({}), false).сервер, undefined);
});

test('сессии и живые ответы: настройки 2.1 — в ключи сборщика', () => {
  const c = н.конфигМонитора(из({
    liveMarkersDir: ' /отметки ', claudeProjectsDir: '/журналы', codexSessionsDb: '/codex.sqlite',
    opencodeSessionsDb: '/opencode.db', externalNames: ['Иванов', ' ', 'банк', 3],
  }), false);
  assert.strictEqual(c.журналы, '/журналы');
  assert.deepStrictEqual(c.панель_сессий, { codex: '/codex.sqlite', opencode: '/opencode.db' });
  assert.deepStrictEqual(c.внешнее, ['Иванов', 'банк']);
  assert.strictEqual(c.живые.старты, '/отметки');
});

test('«живые» и «панель_сессий» уходят целиком: сборщик не сливает вложенное, пороги часов не теряются', () => {
  const c = н.конфигМонитора(из({ liveMarkersDir: '/отметки' }), false);
  assert.deepStrictEqual(c.живые, { старты: '/отметки', часов: 2, фон_часов: 6 });
  assert.deepStrictEqual(н.конфигМонитора(из({ codexSessionsDb: '/c.sqlite' }), false).панель_сессий, { codex: '/c.sqlite', opencode: '' });
  assert.deepStrictEqual(н.конфигМонитора(из({ opencodeSessionsDb: '/o.db' }), false).панель_сессий, { codex: '', opencode: '/o.db' });
});

test('пустые настройки 2.1 не передаются; демо — без настроек', () => {
  const пусто = { liveMarkersDir: ' ', claudeProjectsDir: '', codexSessionsDb: '', opencodeSessionsDb: '  ', externalNames: [''] };
  assert.deepStrictEqual(н.конфигМонитора(из(пусто), false), { личные: [], не_показывать: [] });
  assert.strictEqual(н.конфигМонитора(из({ liveMarkersDir: '/отметки', externalNames: ['банк'] }), true), null);
});

test('пороги 2.1: часы «скоро понадобитесь», пары «ждёт пометки» и «ночь» — только корректные', () => {
  const c = н.конфигМонитора(из({ thresholds: { скоро_понадобитесь_часов: 3, ждёт_пометки_дней: [5, 20], ночь: [23, 6] } }), false);
  assert.strictEqual(c.скоро_понадобитесь_часов, 3);
  assert.deepStrictEqual(c.ждёт_пометки_дней, [5, 20]);
  assert.deepStrictEqual(c.ночь, [23, 6]);
  const плохо = н.конфигМонитора(из({ thresholds: { ждёт_пометки_дней: [5], ночь: [22, 25], скоро_понадобитесь_часов: 1.5 } }), false);
  assert.deepStrictEqual(плохо, { личные: [], не_показывать: [] });
});

test('папка отметок и пересборка по таймеру', () => {
  assert.strictEqual(н.папкаОтметок(из({ liveMarkersDir: ' /отметки ' })), '/отметки');
  assert.strictEqual(н.папкаОтметок(из({})), '');
  // значение из README: ~ — домашняя папка, как у сборщика (os.path.expanduser)
  const дом = path.resolve('/дом');
  assert.strictEqual(н.папкаОтметок(из({ liveMarkersDir: '~/.claude/отметки-ответа' }), дом), path.join(дом, '.claude', 'отметки-ответа'));
  assert.strictEqual(н.папкаОтметок(из({ liveMarkersDir: '~' }), дом), дом);
  // относительный — от папки проектов, без неё проверки нет
  assert.strictEqual(н.папкаОтметок(из({ liveMarkersDir: '_отметки', projectsRoot: абс })), path.join(абс, '_отметки'));
  assert.strictEqual(н.папкаОтметок(из({ liveMarkersDir: '_отметки' })), '');
  assert.strictEqual(н.автосборкаМс(из({ autoRebuildMinutes: 2 })), 120000);
  for (const v of [0, -1, undefined, '5', NaN]) assert.strictEqual(н.автосборкаМс(из({ autoRebuildMinutes: v })), 0, String(v));
});
