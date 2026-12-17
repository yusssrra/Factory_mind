"""Browser end-to-end tests (Python Playwright) against the real backend and a production build of the web app.

    pip install pytest playwright && python -m playwright install chromium   # or set PW_CHROME=/path/to/chrome
    cd frontend && npm run build:e2e        # builds with NEXT_PUBLIC_API_URL=http://localhost:8011
    pytest e2e -q

The fixture starts the API on :8011 (fresh temp storage, offline LLM) and `next start` on :3011.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
API_PORT, WEB_PORT = 8011, 3011
API, WEB = f"http://localhost:{API_PORT}", f"http://localhost:{WEB_PORT}"
AXE = Path(__file__).resolve().parents[1] / "node_modules" / "axe-core" / "axe.min.js"


def _wait(url: str, timeout: float = 120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=3)
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError(f"{url} did not come up")


def _port_free(port: int) -> bool:
    import socket

    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@pytest.fixture(scope="session")
def servers():
    for port in (API_PORT, WEB_PORT):
        if not _port_free(port):
            raise RuntimeError(f"port {port} is busy - stop the old server first (a stale `next start` serves an old build)")
    storage = tempfile.mkdtemp(prefix="fm-e2e-")
    env = {**os.environ, "STORAGE_DIR": storage, "LLM_PROVIDER": "extractive", "EMBEDDING_PROVIDER": "hashing",
           "SCHEDULER_ENABLED": "false", "RATE_LIMIT": "false", "CORS_ORIGINS": WEB, "DATABASE_URL": ""}
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(API_PORT)], cwd=ROOT / "backend", env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    web = subprocess.Popen(["npx", "next", "start", "-p", str(WEB_PORT)], cwd=ROOT / "frontend", stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        _wait(f"{API}/api/health", 180)
        _wait(WEB, 60)
        yield {"api": API, "web": WEB}
    finally:
        import signal

        try:
            os.killpg(web.pid, signal.SIGTERM)  # npx -> next-server child: stop the whole group
        except ProcessLookupError:
            pass
        for p in (web, api):
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(storage, ignore_errors=True)


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        exe = os.environ.get("PW_CHROME") or (shutil.which("google-chrome") if not os.environ.get("PW_BUNDLED") else None)
        b = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, servers):
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    p = ctx.new_page()
    p.set_default_timeout(20000)
    logs: list[str] = []
    p.on("console", lambda m: logs.append(f"{m.type}: {m.text}"))
    p.on("pageerror", lambda e: logs.append(f"pageerror: {e}"))
    p.console_logs = logs
    yield p
    ctx.close()


def login(page, user: str, pw: str):
    page.goto(f"{WEB}/login")
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(pw)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda u: "/login" not in u)
    # sign-in switches the UI to the user's profile language (e.g. Hindi); the tests read English labels
    page.evaluate("localStorage.setItem('fm_lang', 'en')")
    page.reload()
    page.locator("main").wait_for()


def axe(page, context: str = "document") -> list[dict]:
    """Serious/critical WCAG 2 A/AA violations on the current page."""
    page.add_script_tag(path=str(AXE))
    res = page.evaluate("""async (ctx) => (await axe.run(ctx === 'document' ? document : ctx,
        {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']}})).violations
        .filter(v => ['serious', 'critical'].includes(v.impact))
        .map(v => ({id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.slice(0, 3).map(n => n.target.join(' '))}))""", context)
    return res


def api_token(user: str, pw: str) -> str:
    import json

    req = urllib.request.Request(f"{API}/api/auth/login", data=json.dumps({"username": user, "password": pw}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())["access_token"]


def api_call(method: str, path: str, token: str, body: dict | None = None):
    import json

    req = urllib.request.Request(f"{API}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    return json.loads(urllib.request.urlopen(req).read())


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """On failure, save a screenshot and the browser console to e2e/artifacts/ (uploaded by CI)."""
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" and rep.failed and "page" in item.funcargs:
        out = Path(__file__).parent / "artifacts"
        out.mkdir(exist_ok=True)
        name = item.name.replace("/", "_").replace("[", "-").replace("]", "")
        try:
            pg = item.funcargs["page"]
            pg.screenshot(path=str(out / f"{name}.png"), full_page=True)
            (out / f"{name}.log").write_text(f"url: {pg.url}\n" + "\n".join(getattr(pg, "console_logs", [])))
        except Exception:
            pass
