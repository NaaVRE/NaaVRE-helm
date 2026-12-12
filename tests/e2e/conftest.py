import re
from pathlib import Path

import pytest


def _capture_pages(item: pytest.Item) -> None:
    page = item.funcargs.get("page")
    if page is None:
        return

    pages = getattr(item, "_recorded_video_pages", [])
    for context_page in page.context.pages:
        if context_page not in pages:
            pages.append(context_page)
    item._recorded_video_pages = pages


def _finish_videos(item: pytest.Item, failed: bool) -> None:
    pages = getattr(item, "_recorded_video_pages", [])
    if not failed:
        for page in pages:
            video = page.video
            if video is not None:
                try:
                    Path(video.path()).unlink(missing_ok=True)
                except Exception:
                    pass
        return

    multiple_pages = len(pages) > 1
    test_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", item.name).strip("-")
    for index, page in enumerate(pages, start=1):
        video = page.video
        if video is None:
            continue

        try:
            source = Path(video.path())
        except Exception:
            continue
        if not source.is_file():
            continue
        page_suffix = f"-page-{index}" if multiple_pages else ""
        source.replace(source.with_name(f"{test_name}{page_suffix}{source.suffix}"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item: pytest.Item):
    yield
    _capture_pages(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item):
    yield
    _capture_pages(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item: pytest.Item):
    yield

    _capture_pages(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item):
    outcome = yield
    report = outcome.get_result()
    if report.when == "teardown":
        failed = report.failed or getattr(item, "_video_test_failed", False)
        _finish_videos(item, failed)
    elif report.failed:
        item._video_test_failed = True
