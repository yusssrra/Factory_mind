import re

import pytest

from conftest import WEB, api_call, api_token, axe, login

PAGES = ["/", "/work-orders", "/assistant", "/troubleshoot", "/twin", "/assets", "/pm", "/inventory", "/graph",
         "/knowledge", "/team", "/reports", "/costs", "/models", "/notifications", "/admin"]


def test_login_required_and_wrong_password(page):
    page.goto(f"{WEB}/work-orders")
    page.wait_for_url(re.compile(r"/login\?next="))
    assert axe(page) == []
    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password").fill("nope-nope")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("alert").filter(has_text="Wrong username or password").wait_for()


@pytest.mark.parametrize("path", PAGES)
def test_pages_render_without_serious_a11y_violations(page, path):
    login(page, "admin", "admin@123")
    page.goto(f"{WEB}{path}")
    page.locator("main h1").first.wait_for()
    page.wait_for_load_state("networkidle")
    assert not page.get_by_role("alert").filter(has_text=re.compile(r"^\d{3}:")).count(), f"API error on {path}"
    violations = axe(page)
    assert violations == [], violations


def test_work_order_workflow_through_the_ui(page, browser):
    admin = api_token("admin", "admin@123")
    wo = api_call("POST", "/api/work-orders", admin, {"asset_id": "PUMP-102", "title": "E2E: check coupling", "estimated_hours": 1})
    # planner: approve, assign, permit with lockout points
    login(page, "planner", "planner@123")
    page.goto(f"{WEB}/work-orders/{wo['id']}")
    page.get_by_role("button", name="Approve").click()
    page.locator(".stepper li.current", has_text="approved").wait_for()
    page.get_by_role("listitem").filter(has_text=re.compile("ravi|R\\.", re.I)).get_by_role("button", name="Assign").first.click()
    page.get_by_text("Issue permit - lockout / tagout").wait_for()
    for i, box in enumerate(page.locator("form.card .checklist input[type=checkbox]").all()):
        box.check()
        page.get_by_label(re.compile("Lock number for")).nth(i).fill(f"L-{i + 1}")
    page.get_by_role("button", name="Issue permit").click()
    page.locator(".stepper li.current", has_text="permit issued").wait_for()
    assert page.get_by_text(re.compile(r"PTW-\d{8}-\d{3}")).count()
    # technician on a phone: start, checklist, complete
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    tech = ctx.new_page()
    tech.set_default_timeout(20000)
    assigned = api_call("GET", f"/api/work-orders/{wo['id']}", admin)["assigned_to"]
    login(tech, assigned, "tech@123")
    tech.goto(f"{WEB}/work-orders/{wo['id']}")
    tech.get_by_role("button", name="Start work").click()
    tech.locator(".stepper li.current", has_text="in progress").wait_for()
    n = tech.locator(".checklist input[type=checkbox]").count()
    for i in range(n):
        box = tech.locator(".checklist input[type=checkbox]").nth(i)
        box.check()
        tech.wait_for_timeout(400)  # let the save finish before the next box
    tech.get_by_label("What was found and done").fill("Coupling spider worn, replaced and realigned to 0.05 mm")
    tech.get_by_role("button", name="Complete").click()
    tech.locator(".stepper li.current", has_text="done").wait_for()
    assert axe(tech) == []
    ctx.close()
    # planner verifies
    page.reload()
    page.get_by_role("button", name="Verify").click()
    page.locator(".stepper li.current", has_text="verified").wait_for()
    assert api_call("GET", f"/api/work-orders/{wo['id']}", admin)["status"] == "verified"


def test_assistant_streams_grounded_answer(page):
    login(page, "sana", "tech@123")
    page.goto(f"{WEB}/assistant")
    page.get_by_label("Ask a maintenance question").fill("How much grease goes into the 6309 DE bearing?")
    page.get_by_role("button", name="Send").click()
    page.locator(".msg.assistant").filter(has_text="15 g").wait_for()
    helpful = page.get_by_role("button", name="Helpful", exact=True)
    helpful.click()
    page.wait_for_function("document.querySelector('[aria-label=Helpful]').getAttribute('aria-pressed') === 'true'")
    assert page.locator(".history button").count() >= 1  # conversation saved


def test_roles_and_language(page):
    login(page, "ravi", "tech@123")
    nav = page.get_by_role("navigation", name="Main navigation")
    assert nav.get_by_role("link", name="Admin").count() == 0
    assert nav.get_by_role("link", name="Reports").count() == 0
    page.goto(f"{WEB}/admin")
    page.get_by_text("This needs the admin role").wait_for()
    page.get_by_label("Language").select_option("hi")
    nav.get_by_role("link", name="कार्य आदेश").wait_for()
    assert page.evaluate("document.documentElement.lang") == "hi"


def test_mobile_menu_and_offline_assets(browser, servers):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
    p = ctx.new_page()
    login(p, "ravi", "tech@123")
    toggle = p.get_by_role("button", name=re.compile("Menu"))
    toggle.click()
    assert toggle.get_attribute("aria-expanded") == "true"
    p.get_by_role("link", name="Spare Parts").click()
    p.wait_for_url(re.compile("/inventory"))
    assert p.request.get(f"{WEB}/manifest.webmanifest").ok and p.request.get(f"{WEB}/sw.js").ok
    ctx.close()


def test_twin_3d_and_what_if(page):
    login(page, "admin", "admin@123")
    page.goto(f"{WEB}/twin")
    page.get_by_role("button", name="3D").click()
    page.locator(".twin3d canvas").wait_for()
    page.get_by_text("What-if: operating scenario").wait_for()
    page.get_by_label(re.compile("Load:")).fill("120")
    page.get_by_text(re.compile(r"Wear rate")).wait_for()
    page.locator("text=× 1.7").first.wait_for()
