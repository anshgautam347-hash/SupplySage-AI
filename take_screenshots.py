from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
PAGES = {
    "01_dashboard": "/",
    "02_inventory": "/inventory/",
    "03_suppliers": "/suppliers/",
    "04_forecasting": "/forecasting/",
    "05_risk": "/risk/",
    "06_simulation": "/simulation/",
    "07_procurement": "/procurement/",
    "08_logistics": "/logistics/",
    "09_alerts": "/alerts/",
    "10_ai_copilot": "/ai-copilot/",
    "11_workspaces": "/workspaces/",
    "12_ask_stock": "/alerts/ask/",
}

out = Path("screenshots")
shutil.rmtree(out, ignore_errors=True)
out.mkdir()

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto(BASE + "/demo/", wait_until="networkidle")
    for name, path in PAGES.items():
        try:
            page.goto(BASE + path, wait_until="networkidle", timeout=15000)
            page.screenshot(path=out / f"{name}.png", full_page=True)
            print("saved", name)
        except Exception as exc:
            print("skipped", name, exc)
    browser.close()

shutil.make_archive("supplysage_screens", "zip", "screenshots")
print("Done: supplysage_screens.zip")
