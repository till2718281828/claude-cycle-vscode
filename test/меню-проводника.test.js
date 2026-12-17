// Тесты пунктов контекстного меню Explorer без VS Code (vscode подменён). Запуск: node --test
const test = require('node:test');
const assert = require('node:assert');
const path = require('path');
const м = require('../меню-проводника.js');

const f = p => ({ scheme: 'file', fsPath: p });

// Подмена vscode: собирает зарегистрированные команды и вызовы.
function фальшивыйVscode({ выбор, ввод } = {}) {
  const команды = {}, вызовы = [];
  return {
    команды, вызовы,
    commands: {
      registerCommand: (id, fn) => { команды[id] = fn; return { dispose() {} }; },
      executeCommand: async (...a) => { вызовы.push(a); }
    },
    window: {
      showQuickPick: async (items) => (typeof выбор === 'number' ? items[выбор] : undefined),
      showInputBox: async () => ввод
    }
  };
}

test('выбранные пути: одиночный щелчок, выделение, не-файлы отброшены', () => {
  assert.deepStrictEqual(м.выбранныеПути(f('/a/a.xlsx')), ['/a/a.xlsx']);
  assert.deepStrictEqual(м.выбранныеПути(f('/a'), [f('/a'), f('/b')]), ['/a', '/b']);
  assert.deepStrictEqual(м.выбранныеПути({ scheme: 'untitled', fsPath: 'x' }), []);
  assert.deepStrictEqual(м.выбранныеПути(undefined), []);
});

test('тексты запросов', () => {
  const план = м.ЗАГОТОВКИ[0].text;
  assert.ok(м.запросСЗаготовкой(план, ['/a', '/b']).startsWith('Учти "/a", "/b" в плане'));
  assert.strictEqual(м.запросСвой('  сверь  ', ['/a']), 'сверь\n\nФайлы: "/a"');
  assert.strictEqual(м.запросСвой('   ', ['/a']), '');
  assert.strictEqual(м.запросСвой(undefined, ['/a']), '');
  // $& и $$ в имени файла — литерал, не шаблон замены
  assert.ok(м.запросСЗаготовкой(план, ['/d/отчёт$&.xlsx', '/d/a$$b.csv']).startsWith('Учти "/d/отчёт$&.xlsx", "/d/a$$b.csv" в плане'));
});

test('команда открытия выбирается по платформе', () => {
  assert.deepStrictEqual(м.командаОткрытия('win32', 'C:\\x\\к.xlsx'), { cmd: 'explorer.exe', args: ['C:\\x\\к.xlsx'] });
  assert.deepStrictEqual(м.командаОткрытия('darwin', '/x/к.docx'), { cmd: 'open', args: ['/x/к.docx'] });
  assert.deepStrictEqual(м.командаОткрытия('linux', '/x/к.pptx'), { cmd: 'xdg-open', args: ['/x/к.pptx'] });
  assert.deepStrictEqual(м.командаОткрытия('freebsd', '/x'), { cmd: 'xdg-open', args: ['/x'] });
});

test('регистрация: четыре команды, без лишних', () => {
  const vs = фальшивыйVscode();
  const подписки = м.регистрировать(vs);
  assert.strictEqual(подписки.length, 4);
  assert.deepStrictEqual(Object.keys(vs.команды).sort(), [
    'cycleWelcome.openInExcel', 'cycleWelcome.openInPowerPoint', 'cycleWelcome.openInWord', 'cycleWelcome.sendToClaude'
  ]);
});

test('«Отправить в Claude…»: заготовка, свой запрос, отмена, нет файлов', async () => {
  let vs = фальшивыйVscode({ выбор: 1 });
  м.регистрировать(vs);
  await vs.команды['cycleWelcome.sendToClaude'](f('/p/a.md'));
  assert.strictEqual(vs.вызовы.length, 1);
  assert.strictEqual(vs.вызовы[0][0], 'claude-vscode.editor.open');
  assert.ok(vs.вызовы[0][2].startsWith('Разбери "/p/a.md"'));

  vs = фальшивыйVscode({ выбор: 2, ввод: 'сверь' });
  м.регистрировать(vs);
  await vs.команды['cycleWelcome.sendToClaude'](f('/p/a.md'), [f('/p/a.md'), f('/p/b.md')]);
  assert.strictEqual(vs.вызовы[0][2], 'сверь\n\nФайлы: "/p/a.md", "/p/b.md"');

  vs = фальшивыйVscode({ выбор: 2, ввод: '  ' });
  м.регистрировать(vs);
  await vs.команды['cycleWelcome.sendToClaude'](f('/p/a.md'));
  assert.strictEqual(vs.вызовы.length, 0);

  vs = фальшивыйVscode();
  м.регистрировать(vs);
  await vs.команды['cycleWelcome.sendToClaude'](f('/p/a.md'));
  assert.strictEqual(vs.вызовы.length, 0);
  await vs.команды['cycleWelcome.sendToClaude'](undefined);
  assert.strictEqual(vs.вызовы.length, 0);
});

test('«Открыть в …»: запуск по process.platform, не-файлы пропущены', () => {
  const cp = require('child_process');
  const был = cp.spawn, вызовы = [];
  cp.spawn = (cmd, args) => { вызовы.push([cmd, args]); return { on() {}, unref() {} }; };
  try {
    м.открытьПрограммой(f(path.join('x', 'a.xlsx')), [f('q1'), { scheme: 'untitled', fsPath: 'z' }]);
  } finally { cp.spawn = был; }
  assert.deepStrictEqual(вызовы, [[м.командаОткрытия(process.platform, 'q1').cmd, ['q1']]]);
});

test('«Открыть в …»: сбой запуска программы — сообщение, не тишина', () => {
  const cp = require('child_process');
  const был = cp.spawn, сообщения = [];
  cp.spawn = cmd => ({ on(ev, fn) { if (ev === 'error') fn(new Error('spawn ' + cmd + ' ENOENT')); }, unref() {} });
  try {
    м.открытьПрограммой(f('q1'), undefined, t => сообщения.push(t));
  } finally { cp.spawn = был; }
  assert.strictEqual(сообщения.length, 1);
  assert.match(сообщения[0], /не запустилась «.+»: spawn .+ ENOENT/);
});
