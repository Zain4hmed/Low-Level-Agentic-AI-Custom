from urllib.parse import urlparse
from playwright.sync_api import sync_playwright


def navigate_current_tab(url):
    """Navigate the focused tab in the user's debugging-enabled Chromium browser."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only complete http:// or https:// URLs are allowed.")

    endpoint = "http://127.0.0.1:9222"
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(endpoint)
        except Exception as exc:
            raise RuntimeError(
                "Could not attach to Chrome. Start it with --remote-debugging-port=9222 "
                "and a separate --user-data-dir, then retry. "
                f"CDP endpoint: {endpoint}; detail: {exc}"
            )
        if not browser.contexts or not browser.contexts[0].pages:
            browser.close()
            raise RuntimeError("The debugging Chrome has no open tab.")

        pages = browser.contexts[0].pages
        focused_pages = [page for page in pages if page.evaluate("() => document.hasFocus()")]
        visible_pages = [page for page in pages if page.evaluate("() => document.visibilityState === 'visible'")]
        page = (focused_pages or visible_pages or pages)[-1]
        page.goto(url, wait_until="domcontentloaded")
        title = page.title()
        print(f"Opened {page.url} in the focused browser tab{': ' + title if title else ''}.")
        input("Review the browser, then press Enter to disconnect. The browser stays open. ")
        browser.close()

    return {"opened_url": url, "title": title, "submitted": False}
