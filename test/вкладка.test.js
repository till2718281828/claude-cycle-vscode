// Целостность встроенных разделов, объявления package.json и отсутствие личных путей в репозитории. Запуск: node --test
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { FIRST, STEPS, ALIAS, ALLOWED, SERVICE } = require('../встроенные-разделы.js');

const корень = path.join(__dirname, '..');
const pkg = JSON.parse(fs.readFileSync(path.join(корень, 'package.json'), 'utf8'));
const props = pkg.contributes.configuration.properties;

test('файлы разделов есть в media/, первым — монитор', () => {
  assert.strictEqual(STEPS[0].id, FIRST);
  for (const s of STEPS) {
    for (const f of [s.md, s.tail, s.more, ...(s.figs || []).map(x => x.svg)].filter(Boolean)) {
      assert.ok(fs.existsSync(path.join(корень, 'media', f)), `${s.id}: нет media/${f}`);
    }
  }
  for (const f of ['собрать.py', 'пульт.js', 'пульт.css', 'шаблон.html', 'пороги.json', 'команды.json']) {
    assert.ok(fs.existsSync(path.join(корень, 'пульт', f)), `нет пульт/${f}`);
  }
});

test('прежние id разделов ведут в существующие разделы', () => {
  const ids = new Set(STEPS.map(s => s.id));
  for (const [old, now] of Object.entries(ALIAS)) assert.ok(ids.has(now), `${old} → ${now}: раздела нет`);
});

test('команды ссылок разрешены и объявлены в package.json', () => {
  const объявлены = new Set(pkg.contributes.commands.map(c => c.command));
  for (const s of STEPS) {
    for (const l of (s.links || []).filter(Array.isArray)) {
      assert.ok(ALLOWED.has(l[1]), `${s.id}: ${l[1]} нет в ALLOWED`);
      assert.ok(объявлены.has(l[1]), `${s.id}: ${l[1]} нет в package.json`);
    }
  }
  for (const к of ALLOWED) if (!SERVICE.has(к)) assert.ok(объявлены.has(к), `${к} нет в package.json`);
});

test('без настроек — демо и ничего личного: пустые значения по умолчанию', () => {
  assert.strictEqual(props['cycleWelcome.projectsRoot'].default, '');
  assert.strictEqual(props['cycleWelcome.pythonPath'].default, '');
  for (const k of ['links', 'servers', 'personalProjects', 'hiddenProjects']) assert.deepStrictEqual(props['cycleWelcome.' + k].default, [], k);
  assert.strictEqual(props['cycleWelcome.checkMachine'].default, false, 'модуль серверов по умолчанию выключен');
  assert.ok(fs.existsSync(path.join(корень, 'demo', '_активность.json')), 'нет демо');
});

test('в режиме ограниченного доступа пути, Python и серверы — только пользовательские', () => {
  const ограничены = new Set(pkg.capabilities.untrustedWorkspaces.restrictedConfigurations);
  for (const k of ['projectsRoot', 'links', 'projectSections', 'pythonPath', 'servers', 'pipelines', 'serverStatusFile', 'commandsFile']) {
    assert.ok(ограничены.has('cycleWelcome.' + k), k);
  }
  for (const k of ограничены) assert.ok(props[k], `${k} не объявлена`);
});

// Шаблоны собраны из частей, чтобы тест не находил сам себя
const ЛИЧНОЕ = [new RegExp('[A-Za-z]:' + '[\\\\/]{1,2}' + 'Users' + '[\\\\/]{1,2}', 'i'), new RegExp('USER' + 'PROFILE')];
const МИМО = ['.git', 'node_modules', '__pycache__', '.pytest_cache'];

function файлы(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(e =>
    МИМО.includes(e.name) ? [] : e.isDirectory() ? файлы(path.join(dir, e.name)) : [path.join(dir, e.name)]);
}

test('в репозитории нет личных путей', () => {
  const найдено = [];
  for (const f of файлы(корень).filter(f => !/\.(png|vsix)$/i.test(f))) {
    const t = fs.readFileSync(f, 'utf8');
    for (const re of ЛИЧНОЕ) if (re.test(t)) найдено.push(`${path.relative(корень, f)}: ${re}`);
  }
  assert.deepStrictEqual(найдено, []);
});

// Команды из кода: extension.js и модули, которые он регистрирует (меню Explorer).
const зарегистрированы = new Set(['extension.js', 'меню-проводника.js'].flatMap(f =>
  [...fs.readFileSync(path.join(корень, f), 'utf8').matchAll(/registerCommand\('([^']+)'/g)].map(m => m[1])));

test('каждая команда package.json зарегистрирована в коде, и каждая зарегистрированная — объявлена (кроме служебных)', () => {
  const объявлены = new Set(pkg.contributes.commands.map(c => c.command));
  for (const к of объявлены) assert.ok(зарегистрированы.has(к), `${к} объявлена, но не зарегистрирована`);
  for (const к of зарегистрированы) if (!SERVICE.has(к)) assert.ok(объявлены.has(к), `${к} зарегистрирована, но не объявлена`);
});

test('пункты меню ссылаются на объявленные команды', () => {
  const объявлены = new Set(pkg.contributes.commands.map(c => c.command));
  for (const [где, пункты] of Object.entries(pkg.contributes.menus)) {
    for (const п of пункты) assert.ok(объявлены.has(п.command), `${где}: ${п.command} не объявлена`);
  }
});

test('меню Explorer: Office программой по умолчанию и «Отправить в Claude…», без xlsx-review; в палитре их нет', () => {
  const пункты = pkg.contributes.menus['explorer/context'];
  const по = id => пункты.find(п => п.command === 'cycleWelcome.' + id);
  const офис = (id, ext) => {
    assert.strictEqual(по(id).group, 'navigation@9', id);
    assert.strictEqual(по(id).when, `resourceScheme == file && resourceExtname =~ /^\\.(${ext})$/i`, id);
  };
  офис('openInExcel', 'xlsx|xlsm|xls|csv');
  офис('openInWord', 'docx|docm|doc|dotx|rtf');
  офис('openInPowerPoint', 'pptx|pptm|ppt|ppsx|potx');
  assert.deepStrictEqual(по('sendToClaude'), { command: 'cycleWelcome.sendToClaude', group: '5_chat@1', when: 'resourceScheme == file' });
  assert.strictEqual(пункты.length, 4);
  const титулы = Object.fromEntries(pkg.contributes.commands.map(c => [c.command, c.title]));
  assert.deepStrictEqual(['openInExcel', 'openInWord', 'openInPowerPoint', 'sendToClaude'].map(k => титулы['cycleWelcome.' + k]),
    ['Открыть в Excel', 'Открыть в Word', 'Открыть в PowerPoint', 'Отправить в Claude…']);
  const скрыты = new Set(pkg.contributes.menus.commandPalette.filter(п => п.when === 'false').map(п => п.command));
  for (const k of ['openInExcel', 'openInWord', 'openInPowerPoint', 'sendToClaude', 'openAnySession']) assert.ok(скрыты.has('cycleWelcome.' + k), k);
  assert.ok(!pkg.contributes.keybindings, 'сочетаний клавиш нет');
  assert.ok(!JSON.stringify(pkg).includes('xlsxReview') && !JSON.stringify(pkg).includes('pasteFromWindows'));
});

test('своя иконка на Activity Bar: «Сессии» сверху, разделы вкладки ниже', () => {
  const [конт] = pkg.contributes.viewsContainers.activitybar;
  assert.ok(fs.existsSync(path.join(корень, конт.icon)), конт.icon);
  assert.deepStrictEqual(pkg.contributes.views[конт.id].map(v => v.id), ['cycleWelcome.sessions', 'cycleWelcome.sections']);
  assert.strictEqual(pkg.contributes.views.explorer, undefined);
});

test('настройки 2.1: без значений по умолчанию с личным, пути — только пользовательские', () => {
  for (const k of ['liveMarkersDir', 'claudeProjectsDir', 'codexSessionsDb', 'opencodeSessionsDb']) assert.strictEqual(props['cycleWelcome.' + k].default, '', k);
  assert.deepStrictEqual(props['cycleWelcome.externalNames'].default, []);
  assert.strictEqual(props['cycleWelcome.autoRebuildMinutes'].default, 2);
  const ограничены = new Set(pkg.capabilities.untrustedWorkspaces.restrictedConfigurations);
  for (const k of ['liveMarkersDir', 'claudeProjectsDir', 'codexSessionsDb', 'opencodeSessionsDb']) assert.ok(ограничены.has('cycleWelcome.' + k), k);
});
