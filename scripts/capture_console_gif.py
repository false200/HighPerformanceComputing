"""Capture a short animated GIF of the live Lattice topology console."""
from __future__ import annotations

import asyncio
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

OUT_DIR = Path(__file__).resolve().parents[1] / "docs" / "images"
URL = "https://44.206.27.165.nip.io/?capture=1"
FRAMES = 12
INTERVAL_MS = 180


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    hero = OUT_DIR / "console-hero.png"
    gif = OUT_DIR / "console-traffic.gif"
    frames: list[Image.Image] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=1)
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_selector("#statusLine", timeout=30000)
        await page.wait_for_timeout(2000)
        # Fit topology into view
        for _ in range(2):
            await page.click("#btnFit")
            await page.wait_for_timeout(200)
        for _ in range(2):
            await page.click("#btnZoomOut")
            await page.wait_for_timeout(100)
        await page.wait_for_timeout(400)

        # Hero still
        await page.screenshot(path=str(hero), type="png")

        for _ in range(FRAMES):
            raw = await page.screenshot(type="png")
            img = Image.open(__import__("io").BytesIO(raw)).convert("P", palette=Image.ADAPTIVE, colors=128)
            frames.append(img)
            await page.wait_for_timeout(INTERVAL_MS)

        await browser.close()

    frames[0].save(
        gif,
        save_all=True,
        append_images=frames[1:],
        duration=INTERVAL_MS,
        loop=0,
        optimize=True,
    )
    print(f"wrote {hero} ({hero.stat().st_size} bytes)")
    print(f"wrote {gif} ({gif.stat().st_size} bytes)")


if __name__ == "__main__":
    asyncio.run(main())
