"""Render university staff pages that need a browser and keep their text.

Reads targets.json, writes data/kadro_raw.json. Each page is re-read at most
once every KADRO_GUN days (default 6), so a daily run touches only a few pages.
The morning Claude task turns this raw text into directory rows.
"""
import asyncio
import json
import os
import random
import re
import sys
from datetime import datetime

from playwright.async_api import async_playwright

from common import ROOT, TR, load, now_iso, save

EVERY_DAYS = int(os.getenv("KADRO_GUN", "6"))
MAIL_RX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.edu\.tr")


def due(prev, now):
    if not prev or not prev.get("ok"):
        return True
    try:
        last = datetime.fromisoformat(prev["alindi"])
    except (KeyError, ValueError):
        return True
    return (now - last).days >= EVERY_DAYS


async def grab(page, t):
    resp = await page.goto(t["url"], wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(int(t.get("bekle_ms", 3500)))
    data = await page.evaluate(
        "() => ({text: (document.querySelector('main')||document.body).innerText,"
        " html: document.documentElement.outerHTML, title: document.title})"
    )
    return resp.status if resp else 0, data


async def main():
    targets = json.loads((ROOT / "targets.json").read_text(encoding="utf-8"))["sayfalar"]
    old = {s["url"]: s for s in load("kadro_raw.json", {"sayfalar": []})["sayfalar"]}
    now = datetime.now(TR)
    out, hata = [], 0

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(locale="tr-TR", timezone_id="Europe/Istanbul")
        page = await ctx.new_page()
        for t in targets:
            prev = old.get(t["url"])
            if not due(prev, now):
                out.append(prev)
                continue
            rec = {k: t.get(k, "") for k in ("uni", "birim", "bolum", "url")}
            try:
                status, d = await grab(page, t)
                text = "\n".join(l.strip() for l in d["text"].splitlines() if l.strip())
                rec.update({
                    "ok": 200 <= status < 400 and len(text) > 200,
                    "http": status,
                    "baslik": d["title"][:200],
                    "epostalar": sorted(set(MAIL_RX.findall(d["html"]))),
                    "metin": text[:25000],
                })
            except Exception as e:  # noqa: BLE001
                rec.update({"ok": False, "hata": f"{type(e).__name__}: {str(e)[:200]}"})
            rec["alindi"] = now_iso()
            # Keep the last good text when today's read failed.
            if not rec["ok"] and prev and prev.get("ok"):
                rec = {**prev, "son_hata": rec.get("hata") or f"HTTP {rec.get('http')}",
                       "son_deneme": rec["alindi"]}
            hata += 0 if rec.get("ok") else 1
            out.append(rec)
            await asyncio.sleep(random.uniform(2, 4))
        await browser.close()

    save("kadro_raw.json", {"guncelleme": now_iso(), "sayfalar": out})
    print(f"sayfa: {len(out)}, okunamayan: {hata}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
