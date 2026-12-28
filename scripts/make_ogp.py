#!/usr/bin/env python3
"""デモと商品ページの看板（1200x630）。demo/ogp.html → demo/ogp.png   /usr/bin/python3 scripts/make_ogp.py"""
from pathlib import Path
from playwright.sync_api import sync_playwright
d = Path(__file__).resolve().parent.parent / "demo"
with sync_playwright() as p:
    b = p.chromium.launch()
    g = b.new_page(viewport={"width": 1200, "height": 630})
    g.goto((d / "ogp.html").as_uri())
    g.wait_for_timeout(500)
    g.screenshot(path=str(d / "ogp.png"))
    b.close()
