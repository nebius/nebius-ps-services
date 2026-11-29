"""Isolated offline Playwright contexts for task-authored local HTML."""

from contextlib import contextmanager
from pathlib import Path

from preflight import browser_path


@contextmanager
def local_page(source, *, javascript=True, viewport=None, executable=None):
    from playwright.sync_api import Error, sync_playwright

    source = Path(source).resolve(strict=True)
    uri = source.as_uri()
    problems = {"requests": 0, "websockets": 0, "page_errors": 0}
    with sync_playwright() as pw:
        selected = executable or browser_path()
        try:
            browser = pw.chromium.launch(
                **({"executable_path": selected} if selected else {})
            )
        except Error as exc:
            raise ValueError(
                "Chromium unavailable; check the selected executable/browser installation"
            ) from exc
        try:
            context = browser.new_context(
                java_script_enabled=javascript,
                offline=True,
                service_workers="block",
                accept_downloads=False,
                viewport=viewport or {"width": 1280, "height": 900},
            )

            def allowed(request):
                return request.url == uri or request.url.startswith("data:")

            def observe(request):
                if not allowed(request):
                    problems["requests"] += 1

            def route(request_route):
                if allowed(request_route.request):
                    request_route.continue_()
                else:
                    request_route.abort()

            def websocket(socket):
                problems["websockets"] += 1
                socket.close()

            context.on("request", observe)
            context.route("**/*", route)
            context.route_web_socket("**/*", websocket)
            page = context.new_page()
            page.on(
                "pageerror",
                lambda _: problems.__setitem__(
                    "page_errors", problems["page_errors"] + 1
                ),
            )
            page.goto(uri, wait_until="load", timeout=30000)
            page.evaluate("() => document.fonts.ready")
            yield page, problems, browser.version
            context.close()
        except Error as exc:
            raise ValueError(
                "browser operation failed; inspect the authored HTML and local renderer"
            ) from exc
        finally:
            browser.close()


def require_clean(problems):
    if any(problems.values()):
        raise ValueError(
            "HTML attempted dependencies/network activity or raised JavaScript errors"
        )
