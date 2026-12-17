// Настройки вкладки: папка проектов (пусто — встроенное демо), Python для сборщика монитора, настройки монитора
// для сборщика, свои ссылки. Модуль без зависимости от vscode — его покрывают тесты test/*.test.js (node --test).
const os = require('os');
const path = require('path');
const ПО_УМОЛЧАНИЮ = require('./пульт/пороги.json');   // те же значения, что берёт сборщик

const строка = v => (typeof v === 'string' ? v.trim() : '');

// Папка проектов монитора: настройка cycleWelcome.projectsRoot; пусто — демо в папке расширения.
function корень(get, ext) {
  const v = строка(get('projectsRoot'));
  return v ? { путь: v, демо: false } : { путь: path.join(ext, 'demo'), демо: true };
}

// Python для сборщика: настройка cycleWelcome.pythonPath; пусто — python на Windows, python3 на macOS и Linux.
function python(get, platform = process.platform) {
  return строка(get('pythonPath')) || (platform === 'win32' ? 'python' : 'python3');
}

const список = v => (Array.isArray(v) ? v.map(строка).filter(Boolean) : []);
const ПОРОГИ = ['в_работе_дней', 'ждёт_вас_дней', 'утверждён_не_начат_дней', 'бэклог_P1_P2_дней', 'бэклог_P3_дней', 'срок_скоро_дней',
  'скоро_понадобитесь_часов'];
// Пороги-пары: ждёт_пометки_дней [жёлтый, красный] — дни; ночь [начало, конец] — часы 0–23.
const ПАРЫ = { ждёт_пометки_дней: [0, Infinity], ночь: [0, 23] };
const пара = (v, [lo, hi]) => Array.isArray(v) && v.length === 2 && v.every(x => Number.isInteger(x) && x >= lo && x <= hi);

// Настройки монитора для сборщика (--config): поверх пороги.json. Для демо — null: у демо свои (demo/_настройки.json).
// Сборщик накладывает их на пороги.json без слияния вложенных объектов, поэтому «живые» и «панель_сессий» уходят
// целиком: заданное значение поверх значений по умолчанию. Пустые настройки не передаются — остаётся пороги.json.
function конфигМонитора(get, демо) {
  if (демо) return null;
  const out = { личные: список(get('personalProjects')), не_показывать: список(get('hiddenProjects')) };
  const p1 = get('p1Limit');
  if (Number.isInteger(p1) && p1 > 0) out.лимит_P1 = p1;
  const th = get('thresholds');
  for (const k of ПОРОГИ) if (th && Number.isInteger(th[k]) && th[k] >= 0) out[k] = th[k];
  for (const [k, рамки] of Object.entries(ПАРЫ)) if (th && пара(th[k], рамки)) out[k] = th[k];
  const pipes = get('pipelines');
  if (pipes && typeof pipes === 'object' && !Array.isArray(pipes)) out.конвейеры = pipes;
  const srv = строка(get('serverStatusFile'));   // относительный путь сборщик считает от папки проектов
  if (srv) out.сервер = { файл: srv };
  const журналы = строка(get('claudeProjectsDir'));
  if (журналы) out.журналы = журналы;
  const старты = строка(get('liveMarkersDir'));
  if (старты) out.живые = { ...ПО_УМОЛЧАНИЮ.живые, старты };
  const codex = строка(get('codexSessionsDb')), opencode = строка(get('opencodeSessionsDb'));
  if (codex || opencode) {
    out.панель_сессий = { ...ПО_УМОЛЧАНИЮ.панель_сессий };
    if (codex) out.панель_сессий.codex = codex;
    if (opencode) out.панель_сессий.opencode = opencode;
  }
  const внешнее = список(get('externalNames'));
  if (внешнее.length) out.внешнее = внешнее;
  return out;
}

// Папка файлов-отметок начала ответа (cycleWelcome.liveMarkersDir) — как её понимает сборщик: ведущая ~ — домашняя
// папка, относительный путь — от папки проектов (без неё — ''). Пусто — '' (проверки «отвечает сейчас» нет).
function папкаОтметок(get, home = os.homedir()) {
  let p = строка(get('liveMarkersDir'));
  if (p === '~' || p.startsWith('~/') || p.startsWith('~\\')) p = path.join(home, p.slice(1));
  if (!p || path.isAbsolute(p)) return p;
  const root = строка(get('projectsRoot'));
  return root ? path.join(root, p) : '';
}

// Пересборка по таймеру (cycleWelcome.autoRebuildMinutes): миллисекунды; 0, не число или меньше нуля — 0 (выключено).
function автосборкаМс(get) {
  const v = get('autoRebuildMinutes');
  return typeof v === 'number' && Number.isFinite(v) && v > 0 ? v * 60000 : 0;
}

// Свои общие кнопки монитора вместо встроенных (пульт/команды.json): путь к JSON из cycleWelcome.commandsFile;
// относительный — от папки проектов, без неё — нет.
function файлКоманд(get) {
  const p = строка(get('commandsFile'));
  if (!p) return '';
  if (path.isAbsolute(p)) return p;
  const root = строка(get('projectsRoot'));
  return root ? path.join(root, p) : '';
}

// Серверы для проверки портов: [{name, host, port, purpose?}]; неполная запись пропускается.
function серверы(get) {
  const list = get('servers');
  if (!Array.isArray(list)) return [];
  return list.flatMap(s => {
    const name = строка(s && s.name), host = строка(s && s.host), port = s && Number(s.port);
    if (!name || !host || !Number.isInteger(port) || port < 1 || port > 65535) return [];
    return [{ name, host, port, purpose: строка(s.purpose) }];
  });
}

// Свои ссылки из cycleWelcome.links: [{title, path}]. Относительный путь — от папки проектов;
// неполная запись или относительный путь без папки проектов пропускаются.
function своиСсылки(get) {
  const list = get('links');
  if (!Array.isArray(list)) return [];
  const root = строка(get('projectsRoot'));
  return list.flatMap(l => {
    const title = строка(l && l.title), p = строка(l && l.path);
    if (!title || !p) return [];
    if (path.isAbsolute(p)) return [{ title, путь: p }];
    return root ? [{ title, путь: path.join(root, p) }] : [];
  });
}

module.exports = { корень, python, конфигМонитора, папкаОтметок, автосборкаМс, файлКоманд, серверы, своиСсылки };
