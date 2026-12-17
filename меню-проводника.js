// Свои пункты контекстного меню Explorer: «Открыть в Excel / Word / PowerPoint» и «Отправить в Claude…».
// Тексты запросов и команда запуска собираются чистыми функциями (тесты — test/меню-проводника.test.js), vscode нужен только в регистрации.
const path = require('path');

// Заготовки для «Отправить в Claude…»; {файлы} — список путей в кавычках.
const ЗАГОТОВКИ = [
  { label: 'Учесть в плане задачи', text: 'Учти {файлы} в плане текущей задачи этого проекта: найди открытый план, к которому относится, и впиши в нужный шаг или в «Отклонения».' },
  { label: 'Разобрать файл', text: 'Разбери {файлы}: что это, откуда, где используется в проекте, что в нём устарело.' },
  { label: 'Свой запрос…', text: null }
];

function списокФайлов(пути) {
  return пути.map(p => `"${p}"`).join(', ');
}

function запросСЗаготовкой(text, пути) {
  return text.replace('{файлы}', () => списокФайлов(пути));   // функцией: в пути бывают $& и $$, строкой замены они не литерал
}

function запросСвой(свой, пути) {
  const t = (свой || '').trim();
  return t ? `${t}\n\nФайлы: ${списокФайлов(пути)}` : '';
}

// VS Code передаёт (щёлкнутый, выделенные); при множественном выделении берём все.
function выбранныеПути(uri, uris) {
  const все = Array.isArray(uris) && uris.length ? uris : (uri ? [uri] : []);
  return все.filter(u => u && u.scheme === 'file').map(u => u.fsPath);
}

// Команда запуска файла программой по умолчанию: Windows — explorer.exe, macOS — open, остальные — xdg-open.
// На Windows не env.openExternal: он передаёт file:/// с кодированной кириллицей и падает «cannot find the file».
function командаОткрытия(платформа, файл) {
  if (платформа === 'win32') return { cmd: 'explorer.exe', args: [файл] };
  if (платформа === 'darwin') return { cmd: 'open', args: [файл] };
  return { cmd: 'xdg-open', args: [файл] };
}

// Сбой запуска (нет программы открытия, например xdg-open) — в сообщить(текст), а не молча.
function открытьПрограммой(uri, uris, сообщить = () => {}) {
  for (const p of выбранныеПути(uri, uris)) {
    const { cmd, args } = командаОткрытия(process.platform, p);
    const child = require('child_process').spawn(cmd, args, { detached: true, stdio: 'ignore' });
    child.on('error', e => сообщить(`не запустилась «${cmd}»: ${e.message}`));
    child.unref();
  }
}

function регистрировать(vscode) {
  const вClaude = prompt => vscode.commands.executeCommand('claude-vscode.editor.open', undefined, prompt);
  const открыть = (uri, uris) => открытьПрограммой(uri, uris, t => vscode.window.showWarningMessage(`Открыть: ${t}`));
  return [
    vscode.commands.registerCommand('cycleWelcome.openInExcel', открыть),
    vscode.commands.registerCommand('cycleWelcome.openInWord', открыть),
    vscode.commands.registerCommand('cycleWelcome.openInPowerPoint', открыть),
    vscode.commands.registerCommand('cycleWelcome.sendToClaude', async (uri, uris) => {
      const пути = выбранныеПути(uri, uris);
      if (!пути.length) return;
      const выбор = await vscode.window.showQuickPick(ЗАГОТОВКИ, {
        placeHolder: пути.length === 1 ? path.basename(пути[0]) : `${пути.length} файлов`
      });
      if (!выбор) return;
      let prompt;
      if (выбор.text) prompt = запросСЗаготовкой(выбор.text, пути);
      else prompt = запросСвой(await vscode.window.showInputBox({ prompt: 'Что сделать с файлом?' }), пути);
      if (prompt) await вClaude(prompt);
    })
  ];
}

module.exports = { ЗАГОТОВКИ, запросСЗаготовкой, запросСвой, выбранныеПути, командаОткрытия, открытьПрограммой, регистрировать };
