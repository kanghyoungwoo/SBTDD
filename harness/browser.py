"""Local application lifecycle and Playwright setup for independent browser QA."""

from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import os
import socket
import subprocess
from tempfile import TemporaryFile
import time

from .processes import terminate_tree


# Runs inside the selected project Python alongside the existing structured unittest runner.
BOOTSTRAP = r"""
from contextlib import contextmanager
from types import ModuleType
import atexit
try:
    from playwright.sync_api import sync_playwright
    playwright = sync_playwright().start()
    atexit.register(playwright.stop)
    browser = playwright.chromium.launch(channel=os.environ.get("HARNESS_BROWSER_CHANNEL") or None)
    atexit.register(browser.close)
except Exception as error:
    print("HARNESS_BROWSER_SETUP: " + str(error), file=sys.stderr)
    sys.exit(2)

browser_tests = set()
@contextmanager
def browser_page():
    context = browser.new_context()
    context.set_default_timeout(5_000)
    try:
        page = context.new_page()
        page.goto(os.environ["HARNESS_BROWSER_URL"])
        browser_tests.add(active_test_id)
        yield page
    finally:
        context.close()
support = ModuleType("harness_browser")
support.browser_page = browser_page
sys.modules["harness_browser"] = support
"""


@contextmanager
def application(root, config, python):
    with socket.socket() as slot:
        slot.bind(("127.0.0.1", 0))
        port = slot.getsockname()[1]
    path = config.get("path", "/")
    command = [python if arg == "{python}" else arg.replace("{port}", str(port)) for arg in config["start"]]
    with TemporaryFile() as log:
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   env=dict(os.environ, PORT=str(port), PYTHONDONTWRITEBYTECODE="1"),
                                   start_new_session=os.name != "nt", creationflags=(
                                       subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                                       if os.name == "nt" else 0))
        try:
            deadline = time.monotonic() + config.get("timeout_seconds", 30)
            while process.poll() is None and time.monotonic() < deadline:
                connection = HTTPConnection("127.0.0.1", port, timeout=1)
                try:
                    connection.request("GET", path)
                    if 200 <= connection.getresponse().status < 400:
                        break
                except (OSError, HTTPException):
                    pass
                finally:
                    connection.close()
                time.sleep(0.1)
            else:
                log.seek(max(0, log.tell() - 4000))
                raise OSError("Browser QA app did not become ready: " + log.read(4000).decode("utf-8", "replace"))
            yield {"HARNESS_BROWSER_URL": f"http://127.0.0.1:{port}{path}",
                   "HARNESS_BROWSER_CHANNEL": config.get("channel", "")}
        finally:
            terminate_tree(process)
            process.wait()
