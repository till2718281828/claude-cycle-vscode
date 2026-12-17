// Проектные разделы вкладки «Цикл работы»: раздел описывает сам проект JSON-файлом в своём репозитории,
// включает его настройка cycleWelcome.projectSections в файле workspace.
// Модуль без зависимости от vscode — его покрывают тесты test/*.test.js (node --test).
// JSON лежит в репозитории проекта и считается доверенным: пути с «..» за его папку разрешены.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

// Один и тот же файл, названный в cycleWelcome.projectSections дважды (другой регистр буквы диска или букв в имени,
// «..», слэш вместо обратной черты), читается один раз, без сообщения об ошибке: иначе вторая копия была бы
// разделом-ошибкой «занят проектным разделом выше по списку». Оставляет первый из одинаковых, порядок прежний;
// разные файлы с одним id — по-прежнему ошибка у второго (пометить_дубли).
// Чистая функция: получает абсолютные пути, диск не читает; записи пути равны после path.normalize и без учёта
// регистра (Windows).
function без_повторов(пути) {
  const виденные = new Set();
  return пути.filter(п => {
    const ключ = path.normalize(п).toLowerCase();
    if (виденные.has(ключ)) return false;
    виденные.add(ключ);
    return true;
  });
}

// JSON раздела → элемент в форме STEPS (extension.js) с абсолютными путями от папки JSON и путём к самому JSON (json:
// его называет текст ошибки дубля id — пометить_дубли).
// Любая ошибка (нет файла, битый JSON, нет обязательного поля или файла) → раздел с текстом ошибки
// вместо содержимого: поломка видна сразу, остальная вкладка работает.
function загрузить(jsonPath) {
  let j;
  try {
    j = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
    return { ...разобрать(j, path.dirname(jsonPath)), json: jsonPath };
  } catch (e) {
    const текст = `не прочитан \`${jsonPath}\`: ${e.message}`;   // в кавычках — markdown не съест «\_» пути
    // id идёт в <section id> и в селектор data-step — без двоеточий и слэшей пути
    const id = 'project-' + crypto.createHash('md5').update(jsonPath).digest('hex').slice(0, 8);
    const title = j && typeof j.title === 'string' ? j.title : 'Раздел проекта';
    return { id, title, after: j && j.after, json: jsonPath, error: текст, text: текст };
  }
}

function разобрать(j, база) {
  const абс = путь => {
    if (!путь) throw new Error('пустой путь в описании раздела');
    const найден = раскрыть(путь, база);
    if (!найден) throw new Error(`нет файла ${путь}`);
    return найден;
  };
  if (!j || typeof j !== 'object') throw new Error('описание раздела — не объект JSON');
  for (const поле of ['id', 'title', 'md']) if (!j[поле]) throw new Error(`нет поля ${поле}`);
  // id идёт в <section id> и в селектор data-step вкладки — только буквы, цифры, _ и -
  if (!/^[\w-]+$/.test(j.id)) throw new Error(`id «${j.id}» — только латинские буквы, цифры, _ и -`);
  if (typeof j.title !== 'string') throw new Error('title — не строка');
  return {
    id: j.id, title: j.title, after: j.after,
    md: абс(j.md),
    tail: j.tail && абс(j.tail),
    figs: (j.figs || []).map(f => ({ ...f, svg: абс(f.svg) })),
    links: (j.links || []).map(l => {
      if (l.step) return l;
      // битая ссылка помечается сама, раздел со схемой остаётся
      try { return { ...l, file: абс(l.file) }; } catch (e) { return { title: l.title, error: e.message }; }
    })
  };
}

// Путь от папки база; сегмент * — последняя по имени подпапка, в которой остаток пути есть
// («Периоды/*/Состояние выпуска.md» → последний период). Нет файла (или это папка) → null.
function раскрыть(шаблон, база) {
  if (path.isAbsolute(шаблон)) {
    const корень = path.parse(шаблон).root;
    return раскрыть(шаблон.slice(корень.length), корень);
  }
  const [первый, ...остаток] = шаблон.split(/[\\/]/);
  if (первый !== '*') {
    const путь = path.resolve(база, первый);
    if (остаток.length) return раскрыть(остаток.join('/'), путь);
    return fs.existsSync(путь) && fs.statSync(путь).isFile() ? путь : null;
  }
  if (!fs.existsSync(база)) return null;
  const папки = fs.readdirSync(база, { withFileTypes: true }).filter(e => e.isDirectory()).map(e => e.name);
  for (const имя of папки.sort().reverse()) {
    const найден = раскрыть(остаток.join('/'), path.join(база, имя));
    if (найден) return найден;
  }
  return null;
}

// Новый список разделов: каждый проектный — сразу за разделом after (и за проектными, вставленными туда раньше),
// при неизвестном after — в конец. Исходный список не меняется.
function вставить(steps, разделы) {
  const итог = [...steps];
  for (const раздел of разделы) {
    const i = итог.findIndex(s => s.id === раздел.after);
    if (i < 0) { итог.push(раздел); continue; }
    let j = i + 1;
    while (j < итог.length && итог[j].after === раздел.after) j++;
    итог.splice(j, 0, раздел);
  }
  return итог;
}

// Повтор id — раздел-ошибка. Два раздела с одним id на вкладке — два <section id>, и переход
// по id открывает не тот раздел. Раздел, чей id занят встроенным разделом или уже встретился среди проектных выше
// по списку, получает тот же вид, что раздел, не прочитанный загрузить(), с id project-dup-<id>; первый из одинаковых
// проектных остаётся целым. Раздел-ошибка загрузки (error) не помечается и id не занимает (его id — хеш пути).
// Id дубля тоже единственный: project-dup-<id> занят (id повторился ещё раз или его носит другой раздел, в том числе
// ниже по списку) — добавляется номер повтора. Разделы и их список не меняются: дубль — новый объект.
function пометить_дубли(разделы, встроенные) {
  // у extension.js это id STEPS и прежние id пунктов (ключи ALIAS): go() вкладки подставляет вместо прежнего id
  // встроенный раздел, и проектный раздел с таким id открыть было бы нельзя
  const встроен = new Set(встроенные);
  const встречались = new Set();   // id проектных разделов выше по списку
  // все id из JSON и id, выданные дублям: служебный id не отбирает имя у целого раздела ниже по списку
  const занятые = new Set([...встроен, ...разделы.map(s => s.id)]);
  // id с началом база, ещё не занятый; сразу занимается, чтобы следующий дубль не получил тот же
  const свободный = база => {
    let id = база, n = 1;
    while (занятые.has(id)) id = `${база}-${++n}`;
    занятые.add(id);
    return id;
  };
  return разделы.map(s => {
    if (s.error) return s;
    if (!встроен.has(s.id) && !встречались.has(s.id)) { встречались.add(s.id); return s; }
    const причина = встроен.has(s.id) ? 'занят встроенным разделом' : 'занят проектным разделом выше по списку';
    const текст = `id «${s.id}» ${причина}`;
    // без md, figs, tail и links: с md render() покажет содержимое вместо text, с остальным — добавит его к ошибке
    return {
      id: свободный('project-dup-' + s.id), title: s.title, after: s.after, json: s.json,
      error: 'id ' + причина, text: s.json ? `не прочитан \`${s.json}\`: ${текст}` : текст
    };
  });
}

module.exports = { без_повторов, загрузить, раскрыть, вставить, пометить_дубли };
