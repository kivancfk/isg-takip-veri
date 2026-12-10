"""KKTC universities: find their münhal / career pages and keep the text.

Reads kktc_targets.json, writes data/kktc_raw.json. For each university the
homepage is opened, links that look like job / münhal pages are followed
(or the fixed `munhal` URLs in the target are used), and the page text plus
the links on it that look like individual announcements are saved. The
morning Claude task decides which of them are academic vacancies.
"""
import asyncio
import json
import random
import re
import os
import sys
from datetime import datetime
from urllib.parse import urljoin, urlparse

from playwright.async_api import async_playwright

from common import ROOT, TR, load, now_iso, save

EVERY_HOURS = float(os.getenv("KKTC_SAAT", "10"))

KW = re.compile(
    r"münhal|munhal|iş ilan|is-ilan|isilan|kariyer|career|vacanc|job|insan kaynak|"
    r"human-resource|human resource|personel al|akademik personel|academic (staff|position)|"
    r"faculty position|acadpos|employment|istihdam",
    re.I,
)
ITEM = re.compile(r"ilan|münhal|munhal|vacanc|position|duyuru|announcement|akademik|academic|kadro|staff", re.I)
MAX_PAGES = 4


def host(u):
    h = urlparse(u).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def same_site(u, site):
    a, b = host(u), host(site)
    return a == b or a.endswith("." + b) or b.endswith("." + a)


async def links_of(page):
    return await page.evaluate(
        """() => [...document.querySelectorAll('a[href]')].map(a => ({
              t: (a.innerText || a.title || '').replace(/\\s+/g, ' ').trim().slice(0, 140),
              h: a.href})).filter(x => x.h.startsWith('http'))"""
    )


async def open_page(page, url):
    resp = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(2500)
    text = await page.evaluate("() => (document.querySelector('main')||document.body).innerText")
    title = await page.title()
    return (resp.status if resp else 0), title, "\n".join(l.strip() for l in text.splitlines() if l.strip())


async def one(page, t):
    rec = {"uni": t["uni"], "site": t["site"], "ok": False, "sayfalar": []}
    try:
        cands = list(t.get("munhal", []))
        if not cands:
            await open_page(page, t["site"])
            seen = set()
            for l in await links_of(page):
                if l["h"] in seen or not (KW.search(l["t"]) or KW.search(l["h"])):
                    continue
                seen.add(l["h"])
                cands.append(l["h"])
            # prefer the university's own site, then anything else it links to
            cands = sorted(cands, key=lambda u: (not same_site(u, t["site"]), len(u)))
        for url in cands[:MAX_PAGES]:
            try:
                status, title, text = await open_page(page, url)
                items = [l for l in await links_of(page)
                         if same_site(l["h"], url) and l["t"] and ITEM.search(l["t"] + " " + l["h"])]
                uniq, out = set(), []
                for l in items:
                    if l["h"] not in uniq:
                        uniq.add(l["h"]); out.append(l)
                rec["sayfalar"].append({"url": page.url, "http": status, "baslik": title[:200],
                                        "metin": text[:12000], "linkler": out[:40]})
            except Exception as e:  # noqa: BLE001
                rec["sayfalar"].append({"url": url, "hata": f"{type(e).__name__}: {str(e)[:160]}"})
            await asyncio.sleep(random.uniform(1.5, 3))
        rec["ok"] = any(s.get("metin") for s in rec["sayfalar"])
        if not cands:
            rec["hata"] = "ana sayfada münhal/kariyer bağlantısı bulunamadı"
    except Exception as e:  # noqa: BLE001
        rec["hata"] = f"{type(e).__name__}: {str(e)[:200]}"
    rec["alindi"] = now_iso()
    return rec


async def main():
    prev = load("kktc_raw.json", {})
    try:
        age = (datetime.now(TR) - datetime.fromisoformat(prev["guncelleme"])).total_seconds() / 3600
        if age < EVERY_HOURS:
            print(f"KKTC sayfaları {age:.1f} saat önce okundu, bu tur atlandı")
            return 0
    except (KeyError, ValueError):
        pass
    targets = json.loads((ROOT / "kktc_targets.json").read_text(encoding="utf-8"))["universiteler"]
    out = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(locale="tr-TR", timezone_id="Europe/Istanbul")
        page = await ctx.new_page()
        for t in targets:
            out.append(await one(page, t))
            await asyncio.sleep(random.uniform(1.5, 3))
        await browser.close()
    save("kktc_raw.json", {"guncelleme": now_iso(), "universiteler": out})
    print(f"üniversite: {len(out)}, okunan: {sum(r['ok'] for r in out)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
