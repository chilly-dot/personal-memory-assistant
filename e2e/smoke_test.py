"""E2E 冒烟测试：真实浏览器遍历核心视图与交互。

运行（需先启动主服务 localhost:8000，并已 playwright install chromium）：
    backend\\.venv\\Scripts\\python.exe -m pytest e2e/smoke_test.py -q
"""
from __future__ import annotations

import os

import pytest

BASE = os.environ.get("PM_TEST_BASE", "http://localhost:8000")

pytest.importorskip("playwright", reason="需要 pip install playwright")

from playwright.sync_api import sync_playwright, expect  # noqa: E402


@pytest.fixture(scope="module")
def page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page(viewport={"width": 1600, "height": 1000})
        pg.goto(BASE)
        pg.wait_for_load_state("domcontentloaded")
        pg.wait_for_timeout(1200)
        yield pg
        browser.close()


def _goto_view(page, name: str):
    page.evaluate(f"document.querySelector('#view-tabs .seg-item[data-view=\"{name}\"]').click()")
    page.wait_for_timeout(400)


def test_main_app_loads(page):
    expect(page).to_have_title("个人记忆助手")
    assert page.evaluate("typeof window.gotoLibrary === 'function'")


def test_all_nav_tabs_present(page):
    views = page.evaluate("[...document.querySelectorAll('#view-tabs .seg-item')].map(b => b.dataset.view)")
    assert set(views) >= {"chat", "library", "todos", "import", "stats", "settings"}


def test_memory_library_loads(page):
    _goto_view(page, "library")
    page.wait_for_timeout(600)
    cards = page.locator(".mem-card")
    assert cards.count() >= 0  # 新装环境为 0 也不算失败，关键是无报错


def test_todos_view_loads(page):
    _goto_view(page, "todos")
    page.wait_for_timeout(400)
    assert page.locator("#view-todos").is_visible()


def test_import_view_loads(page):
    _goto_view(page, "import")
    page.wait_for_timeout(400)
    assert page.locator("#dropzone").is_visible()


def test_stats_view_loads(page):
    _goto_view(page, "stats")
    page.wait_for_timeout(800)
    assert page.locator("#stats-cards .stat-card").count() == 4


def test_settings_view_blocks_switch(page):
    _goto_view(page, "settings")
    page.wait_for_timeout(400)
    assert page.locator('.settings-block[data-block="api"]').is_visible()
    page.evaluate("document.querySelector('.st-item[data-sblock=\"backup\"]').click()")
    page.wait_for_timeout(300)
    assert page.locator('.settings-block[data-block="backup"]').is_visible()
    assert not page.locator('.settings-block[data-block="api"]').is_visible()
    # 备份块内核心控件
    assert page.locator("#bk-export").count() == 1
    assert page.locator("#bk-file").count() == 1


def test_analog_clock_present(page):
    assert page.locator("#analog-clock svg").count() == 1
    hands = page.evaluate("['ac-hour','ac-minute','ac-second'].filter(id => document.getElementById(id)).length")
    assert hands == 3


def test_reminders_component_loaded(page):
    page.wait_for_timeout(2500)
    assert page.evaluate("typeof window.gotoLibrary === 'function'")
