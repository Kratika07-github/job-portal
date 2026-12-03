"""Shared test setup: every test starts with an empty page cache (app/cache.py), so one test's answer is never
another test's."""

import pytest


@pytest.fixture(autouse=True)
def _empty_page_cache():
    from app import cache

    cache.clear()
    yield
    cache.clear()
