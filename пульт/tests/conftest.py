# -*- coding: utf-8 -*-
"""Фикстура tree — дерево тестовых проектов (pult_tree.py); сторож: настоящие журналы и VS Code тесты не читают."""
import pytest

from pult_tree import S, tree  # noqa: F401


@pytest.fixture(autouse=True)
def _без_настоящих_папок(monkeypatch):
    """Журналы сессий и workspaceStorage — только папки теста: обращение к папкам пользователя — падение теста."""
    def forbidden():
        raise AssertionError("тест обратился к настоящей папке пользователя")
    monkeypatch.setattr(S, "claude_projects_dir", forbidden)
    monkeypatch.setattr(S, "vscode_storage", forbidden)
    monkeypatch.setattr(S, "default_session_dbs", dict)          # базы Codex и OpenCode пользователя — не читать
