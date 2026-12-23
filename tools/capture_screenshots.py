"""Take screenshots of the running web app for the README (docs/images/).

Usage (with the API and the web app running):
    pip install playwright && python -m playwright install --with-deps chromium
    python tools/capture_screenshots.py --url http://localhost:8501 --out docs/images

It opens the app in a headless browser, asks one example question and waits for the real answer,
then captures the Ask, Figures, Search and How it works tabs. Nothing is edited: what the pictures show
is what the app returned.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

QUESTION = "Which company had the highest revenue in FY 2024-25?"
SEARCH = "generative AI strategy"


def settle(page, seconds: float = 1.5) -> None:
    """Wait until Streamlit has finished running the script, then a little longer for charts to draw."""
    page.wait_for_load_state("networkidle")
    for _ in range(120):
        if page.locator('[data-testid="stStatusWidget"]').count() == 0:
            break
        time.sleep(0.5)
    time.sleep(seconds)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8501")
    parser.add_argument("--out", default="docs/images")
    parser.add_argument("--browser", default=None, help="path to a Chrome or Chromium executable (optional)")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        launch = {"args": ["--no-sandbox"]}
        if args.browser:
            launch["executable_path"] = args.browser
        browser = p.chromium.launch(**launch)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1.5)
        page.goto(args.url)
        page.get_by_text("Revenue FY 2024-25").first.wait_for(timeout=120_000)
        settle(page)
        page.screenshot(path=out / "home.png")

        # Ask: click the example question in the sidebar and wait for the real answer
        page.get_by_role("button", name=QUESTION).click()
        page.get_by_text("Sources (").first.wait_for(timeout=180_000)
        settle(page)
        page.set_viewport_size({"width": 1440, "height": 1350})
        settle(page, 1)
        page.screenshot(path=out / "ask.png")

        page.set_viewport_size({"width": 1440, "height": 1250})
        for tab, name in [("Figures", "figures.png"), ("Search", "search.png"), ("How it works", "how_it_works.png")]:
            page.locator('[data-testid="stButtonGroup"]').get_by_text(tab, exact=True).click()
            if tab == "Search":
                box = page.get_by_label("Search the reports")
                box.fill(SEARCH)
                box.press("Enter")
                page.get_by_text("passages, best match first").first.wait_for(timeout=60_000)
            settle(page)
            page.screenshot(path=out / name)
        browser.close()
    for f in sorted(out.glob("*.png")):
        print(f"saved {f} ({f.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
