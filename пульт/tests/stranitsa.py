# -*- coding: utf-8 -*-
"""Отрисовка страницы монитора в headless Chrome или Edge для тестов: render() и разбор DOM по месту (page()).

Браузер тесты берут только по настройке окружения, иначе тесты отрисовки пропускаются:
- PULT_BROWSER — путь к chrome, chromium или msedge;
- PULT_BROWSER_PROFILE — каталог-заготовка профиля браузера; на каждую отрисовку он копируется во временную папку теста.
  В Windows без заготовки тесты пропускаются: новый пустой профиль Chromium при первом запуске проверяет пароль
  учётной записи Windows и может записать неудачный вход. Заготовка — каталог профиля, в котором браузер уже
  запускался (в нём есть файл «Local State»). В Linux и macOS без заготовки берётся пустой временный профиль.

Элементы ищутся по месту: раздел — по шапке, строка — по классу внутри раздела.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
from html.parser import HTMLParser

import pytest

from pult_tree import S

BROWSER = os.environ.get("PULT_BROWSER") or None
PROFILE = os.environ.get("PULT_BROWSER_PROFILE") or None
NODE = shutil.which("node")
PULT_JS = pathlib.Path(S.__file__).resolve().parent / "пульт.js"


def _why_skip():
    if not BROWSER:
        return "нет PULT_BROWSER — тесты отрисовки в браузере пропущены (stranitsa.py)"
    if not pathlib.Path(BROWSER).is_file():
        return f"PULT_BROWSER не найден: {BROWSER}"
    if sys.platform == "win32" and not PROFILE:
        return "Windows без PULT_BROWSER_PROFILE: пустой профиль браузера может записать неудачный вход (stranitsa.py)"
    return None


needs_browser = pytest.mark.skipif(_why_skip() is not None, reason=_why_skip() or "")

ERRORS = ("<script>window.__err = []; window.addEventListener('error', e => window.__err.push(String(e.message || e)));"
          "window.addEventListener('unhandledrejection', e => window.__err.push('promise: ' + String(e.reason)));"
          "document.addEventListener('DOMContentLoaded', () => setTimeout(() => { const d = document.createElement('pre');"
          " d.id = 'test-errors'; d.textContent = JSON.stringify(window.__err); document.body.append(d); }, 0));</script>")
VOID = {"area", "br", "col", "hr", "img", "input", "link", "meta", "path", "circle", "line", "rect"}


def profile(tmp_path):
    """Каталог профиля для одной отрисовки: копия заготовки или пустой."""
    d = tmp_path / "профиль-браузера"
    if d.exists():
        shutil.rmtree(d)
    if PROFILE:
        shutil.copytree(PROFILE, d, ignore=shutil.ignore_patterns("Singleton*", "lockfile", "*.lock"))
    else:
        d.mkdir()
    return d


def render(data, tmp_path, host="Pult.browserHost()", width=None):
    """HTML страницы после отрисовки (--dump-dom); перехват ошибок скрипта — в <pre id="test-errors">."""
    head, sep, tail = S.render_html(data).replace("<head>", "<head>" + ERRORS, 1).rpartition("Pult.browserHost())")
    assert sep, "в шаблоне нет вызова Pult.mount(…, Pult.browserHost())"
    page = tmp_path / "пульт.html"
    page.write_text(head + host + ")" + tail, encoding="utf-8")
    r = subprocess.run([BROWSER, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                        f"--user-data-dir={profile(tmp_path)}", "--virtual-time-budget=5000",
                        *([f"--window-size={width},900"] if width else []), "--dump-dom", page.as_uri()],
                       capture_output=True, timeout=120)
    html = r.stdout.decode("utf-8", "replace")
    assert 'id="test-errors"' in html, "страница не дошла до перехвата ошибок: " + r.stderr.decode("utf-8", "replace")[-500:]
    return html


class El:
    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.kids, self.own = tag, dict(attrs), [], []
        self.cls = (self.attrs.get("class") or "").split()

    def all(self, cls=None, tag=None):
        out = []
        for k in self.kids:
            if (cls is None or cls in k.cls) and (tag is None or k.tag == tag):
                out.append(k)
            out += k.all(cls, tag)
        return out

    def one(self, cls):
        found = self.all(cls)
        assert len(found) == 1, (cls, len(found))
        return found[0]

    @property
    def text(self):
        return "".join(x if isinstance(x, str) else x.text for x in self.own)


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.root = El("root", {})
        self.stack = [self.root]
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        e = El(tag, attrs)
        self.stack[-1].kids.append(e)
        self.stack[-1].own.append(e)
        if tag not in VOID:
            self.stack.append(e)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].kids.append(El(tag, attrs))

    def handle_endtag(self, tag):
        if any(e.tag == tag for e in self.stack[1:]):
            while self.stack.pop().tag != tag:
                pass

    def handle_data(self, data):
        if self.stack[-1].tag not in ("script", "style"):
            self.stack[-1].own.append(data)

    @property
    def errors(self):
        return json.loads(next(e for e in self.root.all(tag="pre") if e.attrs.get("id") == "test-errors").text)

    def heads(self):
        return [s.all("t")[0].text for s in self.root.all("sec") if s.all("t")]

    def section(self, title):
        return next(s for s in self.root.all("sec") if s.all("t") and s.all("t")[0].text == title)

    def rows(self, title):
        """Строки раздела без подчинённых: [(проект, задача, нужно от вас)]."""
        return [(r.all("c2")[0].text, r.all("c3")[0].text, r.all("c4")[0].all("wt")[0].text if r.all("wt") else r.all("c4")[0].text)
                for r in self.section(title).all("row") if "kid" not in r.cls]


def page(data, tmp_path, state="{}", at="12, 0", width=None, day="2026, 9, 16"):
    """Страница с «сейчас» — день day и время at (аргументы new Date; месяц с нуля: 9 — октябрь, как «сегодня» тестового
    дерева) и сохранённым состоянием вкладки state; ошибок скрипта нет."""
    host = ("Object.assign(Pult.browserHost(), { now: () => new Date(%s, %s), getState: () => (%s), setState: () => {}, "
            "resumed: () => true, reload: null })" % (day, at, state))
    p = Page(render(data, tmp_path, host=host, width=width))
    assert p.errors == []
    return p
