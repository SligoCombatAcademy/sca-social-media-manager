"""Run against an isolated test server with a disposable login."""

import os

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.getenv("CHROME", "/usr/bin/chromium"), args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    base = "http://127.0.0.1:8137"
    page.goto(base)
    print(page.url, page.title(), flush=True)
    page.set_default_timeout(5000)
    page.fill("#id_username", "smoke")
    page.fill("#id_password", os.environ["SMOKE_PASSWORD"])
    page.click("button")
    print(page.url, page.locator("body").inner_text()[:100], flush=True)
    page.wait_for_selector(".hero")
    page.screenshot(path="/tmp/mobile.png")
    page.click('[aria-label="Increase total"]')
    page.wait_for_selector(
        '[aria-label="Increase total"][data-value="6"]', timeout=5000
    )
    page.click('[data-mode="0"]')
    page.wait_for_selector('[data-key="reel"]', timeout=5000)
    for path in [
        "library",
        "upload",
        "post",
        "campaign",
        "calendar",
        "connections",
        "settings",
        "brand",
        "reports",
        "analytics",
        "coaches",
        "activity",
    ]:
        assert page.goto(base + "/" + path).ok
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
    page.set_viewport_size({"width": 1340, "height": 900})
    page.goto(base)
    print(page.url, page.title(), flush=True)
    page.set_default_timeout(5000)
    page.screenshot(path="/tmp/desktop.png")
    assert not errors, errors
    print("Mobile, navigation, frequency, custom mode and desktop smoke passed")
    browser.close()
