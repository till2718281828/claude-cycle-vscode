// Тесты модуля проектных разделов. Запуск: node --test
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { загрузить, раскрыть, вставить, пометить_дубли } = require('../проектные-разделы.js');

// Временная папка с файлами { 'отн/путь': 'содержимое' }.
function папка(файлы) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'памятка-'));
  for (const [f, s] of Object.entries(файлы)) {
    fs.mkdirSync(path.dirname(path.join(d, f)), { recursive: true });
    fs.writeFileSync(path.join(d, f), s);
  }
  return d;
}

test('корректный JSON даёт раздел в форме STEPS с абсолютными путями от папки JSON', () => {
  const d = папка({
    'Памятка/раздел.json': JSON.stringify({
      id: 'demo', title: 'Конвейер отчёта', after: 'period', md: 'текст.md', tail: 'правила.md',
      figs: [{ svg: 'схема.svg', title: 'Цикл периода', caption: 'подпись', legend: true }],
      links: [{ title: 'Репозитории', step: 'repos' }, { title: 'Регламент', file: '../Регламент.md' }]
    }),
    'Памятка/текст.md': '# Т', 'Памятка/правила.md': '- п', 'Памятка/схема.svg': '<svg/>', 'Регламент.md': 'р'
  });
  const раздел = загрузить(path.join(d, 'Памятка', 'раздел.json'));
  assert.strictEqual(раздел.error, undefined);
  assert.strictEqual(раздел.id, 'demo');
  assert.strictEqual(раздел.title, 'Конвейер отчёта');
  assert.strictEqual(раздел.after, 'period');
  assert.strictEqual(раздел.md, path.join(d, 'Памятка', 'текст.md'));
  assert.strictEqual(раздел.tail, path.join(d, 'Памятка', 'правила.md'));
  assert.deepStrictEqual(раздел.figs, [{ svg: path.join(d, 'Памятка', 'схема.svg'), title: 'Цикл периода', caption: 'подпись', legend: true }]);
  assert.deepStrictEqual(раздел.links, [{ title: 'Репозитории', step: 'repos' }, { title: 'Регламент', file: path.join(d, 'Регламент.md') }]);
});

for (const [случай, файлы, причина] of [
  ['нет файла', {}, /ENOENT/],
  ['битый JSON', { 'раздел.json': '{ id: ' }, /JSON/],
  ['нет title', { 'раздел.json': JSON.stringify({ id: 'x', md: 'т.md' }), 'т.md': '' }, /title/],
  ['нет файла md', { 'раздел.json': JSON.stringify({ id: 'x', title: 'Х', md: 'нет.md' }) }, /нет\.md/]
]) {
  test(`${случай} → раздел-ошибка с путём и причиной, без исключения`, () => {
    const j = path.join(папка(файлы), 'раздел.json');
    const раздел = загрузить(j);
    assert.match(раздел.error, /^не прочитан /);
    assert.ok(раздел.error.includes(j), раздел.error);
    assert.match(раздел.error, причина);
    assert.ok(раздел.id && раздел.title, 'у раздела-ошибки есть id и title');
  });
}

test('раскрыть: * даёт последнюю по имени папку, где файл есть', () => {
  const d = папка({
    'Периоды/2026-07/Состояние выпуска.md': '', 'Периоды/2026-08/Состояние выпуска.md': '',
    'Периоды/2026-09/Источники/x.txt': ''   // папка без файла — пропускается
  });
  assert.strictEqual(раскрыть('Периоды/*/Состояние выпуска.md', d), path.join(d, 'Периоды', '2026-08', 'Состояние выпуска.md'));
});

test('раскрыть: совпадений нет → null; путь без * → как есть, если файл есть', () => {
  const d = папка({ 'Регламент.md': '' });
  assert.strictEqual(раскрыть('Периоды/*/Состояние выпуска.md', d), null);
  assert.strictEqual(раскрыть('Регламент.md', d), path.join(d, 'Регламент.md'));
  assert.strictEqual(раскрыть('Нет.md', d), null);
});

test('ссылка-шаблон в JSON раскрывается в последний период', () => {
  const d = папка({
    'П/раздел.json': JSON.stringify({ id: 'x', title: 'Х', md: 'т.md', links: [{ title: 'Состояние', file: '../Периоды/*/С.md' }] }),
    'П/т.md': '', 'Периоды/2026-07/С.md': '', 'Периоды/2026-08/С.md': ''
  });
  assert.deepStrictEqual(загрузить(path.join(d, 'П', 'раздел.json')).links, [{ title: 'Состояние', file: path.join(d, 'Периоды', '2026-08', 'С.md') }]);
});

test('вставить: по after — сразу за разделом, неизвестный after — в конец, порядок настройки сохраняется', () => {
  const steps = ['commands', 'cycle', 'repos', 'period', 'rules'].map(id => ({ id }));
  const ids = вставить(steps, [
    { id: 'a', after: 'period' }, { id: 'b', after: 'period' }, { id: 'c', after: 'нет-такого' }, { id: 'd' }
  ]).map(s => s.id);
  assert.deepStrictEqual(ids, ['commands', 'cycle', 'repos', 'period', 'a', 'b', 'rules', 'c', 'd']);
  assert.deepStrictEqual(steps.map(s => s.id), ['commands', 'cycle', 'repos', 'period', 'rules'], 'исходный STEPS не меняется');
});

test('раздел-ошибка: текст для render(), id без символов пути, after из JSON, если он прочитан', () => {
  const d = папка({ 'раздел.json': JSON.stringify({ id: 'x', title: 'Х', after: 'period', md: 'нет.md' }) });
  const раздел = загрузить(path.join(d, 'раздел.json'));
  assert.strictEqual(раздел.text, раздел.error);
  assert.match(раздел.id, /^[\w-]+$/);
  assert.strictEqual(раздел.after, 'period');
});

test('фигура без svg → понятная причина', () => {
  const d = папка({ 'раздел.json': JSON.stringify({ id: 'x', title: 'Х', md: 'т.md', figs: [{ title: 'Ф' }] }), 'т.md': '' });
  assert.match(загрузить(path.join(d, 'раздел.json')).error, /пустой путь/);
});

test('раскрыть: абсолютный путь и шаблон, указывающий на папку', () => {
  const d = папка({ 'Периоды/2026-08/С.md': '' });
  const абсолютный = path.join(d, 'Периоды', '2026-08', 'С.md');
  assert.strictEqual(раскрыть(абсолютный, os.tmpdir()), абсолютный);
  assert.strictEqual(раскрыть('Периоды/*', d), null, 'папка — не файл');
});

test('id не из букв, цифр, _ и - или title не строкой → раздел-ошибка', () => {
  for (const j of [{ id: 'a"]b', title: 'Х', md: 'т.md' }, { id: 'x', title: 5, md: 'т.md' }]) {
    const d = папка({ 'раздел.json': JSON.stringify(j), 'т.md': '' });
    assert.match(загрузить(path.join(d, 'раздел.json')).error || '', /id|title/);
  }
});

test('битая file-ссылка помечается сама, раздел остаётся', () => {
  const d = папка({
    'раздел.json': JSON.stringify({ id: 'x', title: 'Х', md: 'т.md', links: [{ title: 'Есть', file: 'т.md' }, { title: 'Нет', file: 'нет.md' }] }),
    'т.md': ''
  });
  const раздел = загрузить(path.join(d, 'раздел.json'));
  assert.strictEqual(раздел.error, undefined);
  assert.deepStrictEqual(раздел.links[0], { title: 'Есть', file: path.join(d, 'т.md') });
  assert.strictEqual(раздел.links[1].file, undefined);
  assert.match(раздел.links[1].error, /нет\.md/);
});

test('путь в тексте ошибки — в обратных кавычках (markdown не съедает обратные слэши)', () => {
  const j = path.join(папка({}), 'раздел.json');
  assert.ok(загрузить(j).error.startsWith('не прочитан `' + j + '`:'));
});

// ── Дубли id: пометить_дубли(разделы, встроенные) ────────────────────────────────
// целый — раздел в том виде, в каком его даёт разобрать(); непрочитанный — раздел-ошибка загрузки (загрузить при сбое).
const ВСТРОЕННЫЕ = ['pult', 'commands', 'cycle', 'repos'];
const ПОВТОР = 'занят проектным разделом выше по списку';   // хвост причины дубля между проектными; в error перед ним «id »
const целый = (id, прочее = {}) => ({
  id, title: `Раздел ${id}`, after: 'repos', md: `/п/${id}.md`, tail: '/п/правила.md',
  figs: [{ svg: '/п/с.svg', title: 'Схема' }], links: [{ title: 'Ссылка', step: 'repos' }], ...прочее
});
const непрочитанный = (id, текст = 'не прочитан `/п/нет.json`: ENOENT') =>
  ({ id, title: `Раздел ${id}`, after: 'repos', error: текст, text: текст });

test('дубль со встроенным: раздел-ошибка с id project-dup-<id>, причина и id в тексте, без содержимого', () => {
  const d = пометить_дубли([целый('cycle', { title: 'Цикл проекта' })], ВСТРОЕННЫЕ)[0];
  assert.strictEqual(d.id, 'project-dup-cycle');
  assert.strictEqual(d.title, 'Цикл проекта');
  assert.strictEqual(d.after, 'repos');
  assert.strictEqual(d.error, 'id занят встроенным разделом');
  assert.strictEqual(d.text, 'id «cycle» занят встроенным разделом');
  // с md render() покажет содержимое вместо text, с figs, tail и links — добавит их к ошибке
  for (const поле of ['md', 'tail', 'figs', 'links']) assert.strictEqual(d[поле], undefined, поле);
});

test('дубль между двумя проектными: второй — ошибка, первый остаётся целым', () => {
  const первый = целый('obzor', { title: 'Обзор периода' });
  const [a, b] = пометить_дубли([первый, целый('obzor', { title: 'Обзор периода, второй JSON' })], ВСТРОЕННЫЕ);
  assert.strictEqual(a, первый, 'первый — тот же целый раздел');
  assert.strictEqual(b.id, 'project-dup-obzor');
  assert.strictEqual(b.title, 'Обзор периода, второй JSON');
  assert.strictEqual(b.error, 'id ' + ПОВТОР);
  assert.strictEqual(b.text, `id «obzor» ${ПОВТОР}`);
});

test('три одинаковых: первый цел, второй и третий — ошибки с разными id', () => {
  const итог = пометить_дубли([целый('obzor'), целый('obzor'), целый('obzor')], ВСТРОЕННЫЕ);
  assert.deepStrictEqual(итог.map(s => s.id), ['obzor', 'project-dup-obzor', 'project-dup-obzor-2']);
  assert.deepStrictEqual(итог.map(s => s.error), [undefined, 'id ' + ПОВТОР, 'id ' + ПОВТОР]);
});

test('без дублей список не меняется: те же разделы в том же порядке', () => {
  const список = [целый('obzor'), целый('plan'), целый('project-dup-obzor')];
  const итог = пометить_дубли(список, ВСТРОЕННЫЕ);
  assert.strictEqual(итог.length, список.length);
  assert.ok(итог.every((s, i) => s === список[i]), 'разделы — те же объекты, не копии');
});

test('раздел-ошибка загрузки (error) в проверке дублей не участвует: сам не помечается и id не занимает', () => {
  for (const [пояснение, список] of [
    ['id встроенного раздела — остаётся ошибкой загрузки', [непрочитанный('cycle'), целый('obzor')]],
    ['id выше по списку не занимает — целый с тем же id не помечается', [непрочитанный('obzor'), целый('obzor')]],
    ['после целого с тем же id — не становится дублем', [целый('obzor'), непрочитанный('obzor')]]
  ]) {
    const итог = пометить_дубли(список, ВСТРОЕННЫЕ);
    assert.strictEqual(итог.length, список.length, пояснение);
    assert.ok(итог.every((s, i) => s === список[i]), пояснение);
  }
});

test('id дубля не повторяет id другого раздела, когда project-dup-<id> занят им', () => {
  // другой раздел с таким id стоит раньше — дубль получает номер повтора
  assert.deepStrictEqual(
    пометить_дубли([целый('obzor'), целый('project-dup-obzor'), целый('obzor')], ВСТРОЕННЫЕ).map(s => s.id),
    ['obzor', 'project-dup-obzor', 'project-dup-obzor-2']);
  // позже — тоже: служебный id не отбирает имя у целого раздела, и тот не теряет содержимое
  const третий = целый('project-dup-obzor');
  const итог = пометить_дубли([целый('obzor'), целый('obzor'), третий], ВСТРОЕННЫЕ);
  assert.deepStrictEqual(итог.map(s => s.id), ['obzor', 'project-dup-obzor-2', 'project-dup-obzor']);
  assert.strictEqual(итог[2], третий);
});

test('два JSON с одним id (через загрузить): второй — ошибка с путём JSON в тексте, во вкладке один раздел с этим id', () => {
  const d = папка({
    'а.json': JSON.stringify({ id: 'obzor', title: 'Обзор периода', after: 'repos', md: 'т.md' }),
    'б.json': JSON.stringify({ id: 'obzor', title: 'Обзор периода, второй JSON', after: 'repos', md: 'т.md' }),
    'т.md': '# Т'
  });
  const пути = ['а', 'б'].map(n => path.join(d, n + '.json'));
  const итог = пометить_дубли(пути.map(загрузить), ВСТРОЕННЫЕ);
  assert.deepStrictEqual(итог.map(s => s.json), пути);
  assert.deepStrictEqual(итог.map(s => s.id), ['obzor', 'project-dup-obzor']);
  assert.strictEqual(итог[1].title, 'Обзор периода, второй JSON');
  assert.strictEqual(итог[1].text, `не прочитан \`${пути[1]}\`: id «obzor» ${ПОВТОР}`);
  assert.deepStrictEqual(
    вставить(ВСТРОЕННЫЕ.map(id => ({ id })), итог).map(s => s.id),
    ['pult', 'commands', 'cycle', 'repos', 'obzor', 'project-dup-obzor']);
});

// ── Повтор файла и прежние id пунктов ─────────────────────────────────
const { без_повторов } = require('../проектные-разделы.js');

test('без_повторов: один файл под разными записями пути — один раз, первая запись; порядок прежний', () => {
  // пути — средствами path текущей ОС: на Linux обратная косая черта не разделитель (CI идёт на ubuntu)
  const к = path.resolve('a');
  const пути = [path.join(к, 'x.json'), path.join(к, 'y.json'), path.join(к, 'X.JSON'), path.join(к, 'b', '..', 'x.json')];
  const итог = без_повторов(пути);
  assert.deepStrictEqual(итог, [пути[0], пути[1]]);
  assert.ok(итог[0] === пути[0] && итог[1] === пути[1], 'те же строки, что в исходном списке, в том же порядке');
  assert.strictEqual(пути.length, 4, 'исходный список не меняется');
});

test('без_повторов: пустой список → пустой', () => {
  assert.deepStrictEqual(без_повторов([]), []);
});

test('битый JSON дважды → один раздел-ошибка (без_повторов, затем загрузить)', () => {
  const d = папка({ 'раздел.json': '{ id: ' });
  const первый = path.join(d, 'раздел.json');
  const итог = без_повторов([первый, path.join(d, 'РАЗДЕЛ.JSON')]).map(загрузить);
  assert.strictEqual(итог.length, 1);
  assert.match(итог[0].error, /JSON/);
  assert.ok(итог[0].error.includes(первый), итог[0].error);
});

test('разные файлы с одним id (через без_повторов и загрузить): второй — по-прежнему раздел-ошибка', () => {
  const d = папка({
    'а.json': JSON.stringify({ id: 'obzor', title: 'Обзор периода', after: 'repos', md: 'т.md' }),
    'б.json': JSON.stringify({ id: 'obzor', title: 'Обзор периода, второй JSON', after: 'repos', md: 'т.md' }),
    'т.md': '# Т'
  });
  const итог = пометить_дубли(без_повторов(['а', 'б'].map(n => path.join(d, n + '.json'))).map(загрузить), ВСТРОЕННЫЕ);
  assert.deepStrictEqual(итог.map(s => s.id), ['obzor', 'project-dup-obzor']);
  assert.strictEqual(итог[0].error, undefined);
  assert.strictEqual(итог[1].text, `не прочитан \`${path.join(d, 'б.json')}\`: id «obzor» ${ПОВТОР}`);
});

test('раздел с id links при занятых pult и links — раздел-ошибка «занят встроенным разделом»; раздел с id svoi цел', () => {
  const ссылки = целый('links'), свой = целый('svoi');
  const итог = пометить_дубли([ссылки, свой], ['pult', 'links']);
  assert.strictEqual(итог[0].id, 'project-dup-links');
  assert.strictEqual(итог[0].error, 'id занят встроенным разделом');
  assert.strictEqual(итог[0].text, 'id «links» занят встроенным разделом');
  for (const поле of ['md', 'tail', 'figs', 'links']) assert.strictEqual(итог[0][поле], undefined, поле);
  assert.strictEqual(итог[1], свой, 'тот же целый раздел');
});

// projectSteps() — в extension.js, а тот требует vscode, которого нет под node --test: функция берётся из текста
// модуля, как он есть, с подменой одного require (vscode — подменный, остальные модули — настоящие).
// настройка — cycleWelcome.projectSections уровня workspace, файлОкна — путь к файлу .code-workspace.
function разделыОкна(настройка, файлОкна) {
  const файл = path.join(__dirname, '..', 'extension.js');
  const vscode = { workspace: {
    getConfiguration: () => ({ inspect: () => ({ workspaceValue: настройка }) }),
    workspaceFile: { scheme: 'file', fsPath: файлОкна }
  } };
  const изРасширения = require('node:module').createRequire(файл);
  const собрать = new Function('require', 'exports', 'module', '__dirname', '__filename',
    fs.readFileSync(файл, 'utf8') + '\nreturn projectSteps;');
  return собрать(p => p === 'vscode' ? vscode : изРасширения(p), {}, {}, path.dirname(файл), файл)();
}

test('projectSteps: файл, названный в настройке дважды (другой регистр), читается один раз — один раздел, без ошибки', () => {
  const d = папка({
    'окно.code-workspace': '{}',
    'Памятка/битый.json': '{ id: ',
    'Памятка/раздел.json': JSON.stringify({ id: 'svoi', title: 'Свой раздел', md: 'т.md' }), 'Памятка/т.md': '# Т'
  });
  const окно = path.join(d, 'окно.code-workspace');
  const битый = разделыОкна(['Памятка/битый.json', 'ПАМЯТКА/битый.json'], окно);
  assert.strictEqual(битый.length, 1, 'битый JSON дважды → один раздел-ошибка');
  assert.match(битый[0].error, /JSON/);
  assert.ok(битый[0].error.includes(path.join(d, 'Памятка', 'битый.json')), битый[0].error);
  const целыйРаздел = разделыОкна(['Памятка/раздел.json', 'ПАМЯТКА/раздел.json'], окно);
  assert.strictEqual(целыйРаздел.length, 1);
  assert.strictEqual(целыйРаздел[0].error, undefined, 'без сообщения об ошибке');
  assert.strictEqual(целыйРаздел[0].id, 'svoi');
  assert.strictEqual(целыйРаздел[0].md, path.join(d, 'Памятка', 'т.md'));
});

test('projectSteps: раздел с прежним id пункта (links) — раздел-ошибка «занят встроенным разделом»; свой id (svoi) цел', () => {
  const d = папка({
    'окно.code-workspace': '{}',
    'ссылки.json': JSON.stringify({ id: 'links', title: 'Ссылки проекта', md: 'т.md' }),
    'свои.json': JSON.stringify({ id: 'svoi', title: 'Свой раздел', md: 'т.md' }),
    'т.md': '# Т'
  });
  const итог = разделыОкна(['ссылки.json', 'свои.json'], path.join(d, 'окно.code-workspace'));
  assert.deepStrictEqual(итог.map(s => s.id), ['project-dup-links', 'svoi']);
  assert.strictEqual(итог[0].error, 'id занят встроенным разделом');
  assert.strictEqual(итог[0].text, `не прочитан \`${path.join(d, 'ссылки.json')}\`: id «links» занят встроенным разделом`);
  assert.strictEqual(итог[1].error, undefined);
  assert.strictEqual(итог[1].md, path.join(d, 'т.md'));
});
