"""PDF 13.4 in real browsers: four separate Chromium sessions (guest1 watches, guest2 books, guest3 has no live
connection and submits stale dates, host11 replies and approves). Screenshots and checks go to OUT.

    .venv/Scripts/python -m pip install playwright && .venv/Scripts/python -m playwright install chromium
    .venv/Scripts/python evidence/realtime/ui_two_browsers.py 2027-01-26 2027-01-28 evidence/realtime/ui

Needs the stack up and seeded and the frontend on :5173 (cd frontend && npm run dev). Use dates that are still free.
"""

import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

UI = "http://localhost:5173"
PROP = "e1bbb8cd-7e3a-4f07-a9fd-28e6e271fff9"
CHECK_IN, CHECK_OUT = sys.argv[1], sys.argv[2]
OUT = Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
results: list[tuple[str, str]] = []
problems: list[str] = []


def check(name, ok, detail=""):
    results.append((name, ("PASS" if ok else "FAIL") + (f"  {detail}" if detail else "")))


def new_page(browser, label):
    ctx = browser.new_context(viewport={"width": 1366, "height": 1000})
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())
    page.on(
        "console",
        lambda m: m.type == "error"
        and "Failed to load resource" not in m.text
        and problems.append(f"[{label} console] {m.text[:200]}"),
    )
    page.on("pageerror", lambda e: problems.append(f"[{label} pageerror] {str(e)[:200]}"))
    page.on(
        "response",
        lambda r: r.status >= 400 and problems.append(f"[{label} HTTP {r.status}] {r.request.method} {r.url}"),
    )
    return ctx, page


def login(page, email, role):
    page.goto(f"{UI}/login")
    page.get_by_role("button", name=role, exact=True).click()
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill("password123")
    page.get_by_role("button", name="Log in").click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=15000)


def open_property(page):
    page.goto(f"{UI}/properties/{PROP}")
    expect(page.get_by_text("Availability", exact=True)).to_be_visible(timeout=15000)
    page.wait_for_timeout(1500)  # let the WebSocket connect and subscribe


def pick_dates(page):
    page.get_by_label("Check in").fill(CHECK_IN)
    page.get_by_label("Check out").fill(CHECK_OUT)


def booked_days(page):
    return page.locator("span.bg-red-100.line-through").count()


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx_a, a = new_page(browser, "guest1")
    ctx_b, b = new_page(browser, "guest2")
    ctx_c, c = new_page(browser, "guest3 no-ws")
    ctx_h, h = new_page(browser, "host11")

    # guest3 is a browser whose live connection is down, to show the stale submit being refused
    c.route_web_socket("**/ws**", lambda ws: ws.close())

    login(a, "guest1@stayshare.dev", "guest")
    login(b, "guest2@stayshare.dev", "guest")
    login(c, "guest3@stayshare.dev", "guest")
    login(h, "host11@stayshare.dev", "host")
    for p in (a, b, c):
        open_property(p)
        pick_dates(p)

    book_a = a.get_by_role("button", name="Request to book")
    check("before: dates free, Request to book enabled in browser 1", book_a.is_enabled())
    a.evaluate("window.__noReload = 'still-here'")
    red_before = booked_days(a)
    a.screenshot(path=OUT / "1_guest1_before.png", full_page=True)

    # ---- guest 2 books
    t0 = time.perf_counter()
    b.get_by_role("button", name="Request to book").click()
    alert = a.get_by_text("Those dates overlap an existing booking")
    expect(alert).to_be_visible(timeout=10000)
    seen_ms = (time.perf_counter() - t0) * 1000
    check("guest1 sees the dates taken without refresh", True, f"{seen_ms:.0f} ms after guest2 clicked")
    check("within ~1 s (DoD)", seen_ms <= 1500, f"{seen_ms:.0f} ms")
    check("no page reload in browser 1", a.evaluate("window.__noReload") == "still-here")
    check("browser 1 submit button disabled", book_a.is_disabled())
    a.wait_for_timeout(500)
    red_after = booked_days(a)
    check("calendar greyed out the booked nights", red_after - red_before >= 2, f"red days {red_before} -> {red_after}")
    a.screenshot(path=OUT / "2_guest1_after_live_update.png", full_page=True)

    expect(b.get_by_text("Request sent.")).to_be_visible(timeout=15000)
    check("guest2 sees PENDING", True)
    b.screenshot(path=OUT / "3_guest2_pending.png", full_page=True)

    # ---- stale submit from a browser that missed the push
    c.get_by_role("button", name="Request to book").click()
    stale = c.get_by_text("Pick other dates")
    try:
        expect(stale).to_be_visible(timeout=10000)
        check("stale submit refused with a clear message", True, c.locator("[role=alert]").first.inner_text()[:120])
    except AssertionError:
        check("stale submit refused with a clear message", False, c.locator("body").inner_text()[-300:])
    c.screenshot(path=OUT / "4_guest3_stale_submit.png", full_page=True)

    # ---- live message guest2 -> host11
    b.goto(f"{UI}/properties/{PROP}")
    b.get_by_role("button", name="Message host").click()
    b.wait_for_url("**/messages/**", timeout=15000)
    thread_url = b.url
    h.goto(thread_url)
    expect(h.get_by_placeholder("Write a message")).to_be_visible(timeout=15000)
    h.wait_for_timeout(1500)
    h.evaluate("window.__noReload = 'still-here'")
    text = f"Hi, is early check-in possible? {int(time.time())}"
    t0 = time.perf_counter()
    b.get_by_placeholder("Write a message").fill(text)
    b.get_by_role("button", name="Send").click()
    try:
        expect(h.get_by_text(text)).to_be_visible(timeout=10000)
        check(
            "host sees the message without refresh",
            h.evaluate("window.__noReload") == "still-here",
            f"{(time.perf_counter() - t0) * 1000:.0f} ms",
        )
    except AssertionError:
        check("host sees the message without refresh", False)
    h.screenshot(path=OUT / "5_host_thread_live.png", full_page=True)

    # ---- host approves, guest2 sees CONFIRMED live
    b.goto(f"{UI}/properties/{PROP}")
    b.wait_for_timeout(1500)
    h.goto(f"{UI}/host/reservations")
    row = h.locator("tr, li, div").filter(has_text=CHECK_IN).filter(has=h.get_by_role("button", name="Approve")).last
    try:
        row.get_by_role("button", name="Approve").click(timeout=15000)
        toast = b.get_by_text("Booking confirmed")
        expect(toast).to_be_visible(timeout=10000)
        check("guest2 gets a live 'Booking confirmed' toast", True)
    except Exception as e:  # noqa: BLE001
        check("guest2 gets a live 'Booking confirmed' toast", False, str(e)[:150])
    h.screenshot(path=OUT / "6_host_reservations.png", full_page=True)
    b.screenshot(path=OUT / "7_guest2_confirmed_toast.png", full_page=True)
    browser.close()

w = max(len(n) for n, _ in results)
for n, r in results:
    print(f"{n:<{w}}  {r}")
print("\nproblems seen in the browsers:" if problems else "\nno console errors or 5xx responses")
for p in problems:
    print("  " + p)
sys.exit(0 if all(r.startswith("PASS") for _, r in results) else 1)
