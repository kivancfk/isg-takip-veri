"""Collect academic job ilanları from ilan.gov.tr (category 8, kamu-akademik personel).

Writes data/ilan_gov.json. Already known ilanlar are not re-opened, so a normal
daily run only loads the list pages plus the new detail pages.
"""
import asyncio
import os
import random
import re
import sys
from datetime import date, timedelta

from playwright.async_api import async_playwright

from common import isg_lines, load, now_iso, save, today, tr_date

BASE = "https://www.ilan.gov.tr"
LIST_URL = BASE + "/ilan/kategori/8/kamu-akademik-personel?ats=5&currentPage={page}"
MAX_PAGES = int(os.getenv("ILAN_MAX_PAGES", "8"))   # 12 ilan per page
ID_RX = re.compile(r"^/ilan/(\d+)(?:/|$)")
LABELLED_DATE_RX = re.compile(
    r"^(Duyuru Başlama|Son Başvuru|Ön Değerlendirme|Sınav Giriş|Sonuç Açıklama)"
    r"\s*Tarihi\s*:?\s*(\d{2}\.\d{2}\.\d{4})",
    re.I | re.M,
)
SON_FREE_RX = re.compile(r"son\s+başvuru\s+tarihi\s*:?\s*(\d{2}\.\d{2}\.\d{4})", re.I)

# How to apply. Read from the full text (the stored metin is truncated).
METHOD_RX = {
    "Online": re.compile(r"e-?devlet|çevrim\s*içi|online|elektronik\s+ortam|başvuru\s+(?:sistemi|modülü|portalı)"
                         r"|sistem(?:i|imiz)?\s+üzerinden|\.edu\.tr\S*\s+(?:adresi\s+)?üzerinden", re.I),
    "Elden": re.compile(r"şahsen|elden|bizzat", re.I),
    "Posta": re.compile(r"(?<![eE]-)(?<![eE]\s)\b(?:posta(?!\s*hizmet)|kargo|iadeli\s+taahhütlü)", re.I),
    "E-posta": re.compile(r"e-?posta\s+(?:yoluyla|yolu\s+ile|ile|adresine)", re.I),
}
APPLY_RX = re.compile(r"başvur|müracaat", re.I)
NEG_RX = re.compile(r"kabul\s+edilme|dikkate\s+alınma|işleme\s+alınma|geçersiz", re.I)
UNVAN_RX = {
    "Profesör": re.compile(r"\bprofesör\b|\bprof\.", re.I),
    "Doçent": re.compile(r"\bdoçent\b|\bdoç\.", re.I),
    "Dr. Öğr. Üyesi": re.compile(r"dr\.?\s*öğr(?:\.|etim)\s*üyesi|doktor\s+öğretim\s+üyesi", re.I),
    "Öğretim Görevlisi": re.compile(r"öğretim\s+görevlisi|öğr\.\s*gör\.", re.I),
    "Araştırma Görevlisi": re.compile(r"araştırma\s+görevlisi|arş\.\s*gör\.", re.I),
}


def basvuru_fields(text):
    """Sentences about how to apply, and a rough list of methods (the morning task refines it)."""
    sents = [x.strip() for x in re.split(r"(?<=[.;:])\s+|\n+", text) if x.strip()]
    satir, yes, no = [], set(), set()
    for x in sents:
        hits = [m for m, rx in METHOD_RX.items() if rx.search(x)]
        if not hits or not (APPLY_RX.search(x) or "posta" in x.lower()):
            continue
        satir.append(x[:300])
        neg = NEG_RX.search(x) and not re.search(r"gecikme|eksik", x, re.I)
        (no if neg else yes).update(hits)
    yontem = [m for m in METHOD_RX if m in yes]
    unvan = [u for u, rx in UNVAN_RX.items() if rx.search(text)]
    return {"basvuru_satirlar": satir[:15], "basvuru": yontem,
            "basvuru_red": [m for m in METHOD_RX if m in no and m not in yes], "unvanlar": unvan}


async def pause(lo=1.5, hi=3.0):
    await asyncio.sleep(random.uniform(lo, hi))


async def read_list(page, n, tries=3):
    """List page with retries: ilan.gov.tr is sometimes slow for a minute."""
    for i in range(tries):
        try:
            await page.goto(LIST_URL.format(page=n), wait_until="domcontentloaded", timeout=90000)
            await page.wait_for_selector('a[href^="/ilan/"] .search-results-row', timeout=60000)
            break
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            await asyncio.sleep(30 * (i + 1))
    return await page.evaluate(
        """() => [...document.querySelectorAll('a[href^="/ilan/"]')]
              .filter(a => a.querySelector('.search-results-row'))
              .map(a => ({href: a.getAttribute('href'), title: a.title || '',
                          lines: a.innerText.split('\\n').map(s => s.trim()).filter(Boolean)}))"""
    )


async def read_detail(page, url):
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    # The text is rendered by Angular after load; wait until it is really there.
    await page.wait_for_function(
        "() => (document.querySelector('main')||document.body).innerText.includes('İlan Metni')",
        timeout=45000,
    )
    await page.wait_for_timeout(1200)
    return await page.evaluate(
        "() => ({main: (document.querySelector('main')||document.body).innerText,"
        " body: document.body.innerText})"
    )


def card_fields(card):
    lines = card["lines"]
    kod = next((l for l in lines if re.fullmatch(r"[A-ZÇĞİÖŞÜ]{2,5}\d{4,}", l)), "")
    return {
        "kurum": lines[0] if lines else "",
        "baslik": lines[1] if len(lines) > 1 else card["title"],
        "kod": kod,
        "il": lines[-1] if len(lines) >= 4 else "",
    }


def detail_fields(main, body):
    dates = {k.lower(): tr_date(v) for k, v in LABELLED_DATE_RX.findall(body)}
    son = dates.get("son başvuru", "")
    if not son:
        m = SON_FREE_RX.search(body)
        son = tr_date(m.group(1)) if m else ""
    # The last plain date on the page is the publication date shown under the text.
    all_dates = re.findall(r"\d{2}\.\d{2}\.\d{4}", body)
    yayin = dates.get("duyuru başlama", "") or (tr_date(all_dates[-1]) if all_dates else "")
    lines = [l.strip() for l in main.splitlines() if l.strip()]
    try:
        i = lines.index(next(l for l in lines if l.startswith("İlan Metni")))
        kategori = " › ".join(lines[2:i - 1])
    except StopIteration:
        kategori = ""
    return {
        "kategori": kategori,
        "yayin": yayin,
        "son": son,
        "son_kaynak": "ilan sayfası" if son else "",
        "takvim": {k: v for k, v in dates.items()},
        "isg": bool(isg_lines(main, 1)),
        "isg_satirlar": isg_lines(main),
        "metin": main[:9000],
        **basvuru_fields(main),
    }


def prune(ilanlar):
    t = date.fromisoformat(today())
    keep = {}
    for k, v in ilanlar.items():
        ref = v.get("son") or v.get("yayin") or v.get("ilk_gorulme", "")[:10]
        try:
            age = (t - date.fromisoformat(ref)).days
        except ValueError:
            age = 0
        if age <= 120:
            keep[k] = v
    return keep


async def main():
    store = load("ilan_gov.json", {"ilanlar": {}})
    ilanlar = store.get("ilanlar", {})
    durum = {"ok": True, "liste_sayfa": 0, "yeni": 0, "hata": []}
    now = now_iso()

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(locale="tr-TR", timezone_id="Europe/Istanbul")
        page = await ctx.new_page()

        seen_any_new = False
        for n in range(1, MAX_PAGES + 1):
            try:
                cards = await read_list(page, n)
            except Exception as e:  # noqa: BLE001
                durum["hata"].append(f"liste {n}: {type(e).__name__}: {str(e)[:200]}")
                if n == 1:
                    durum["ok"] = False
                break
            durum["liste_sayfa"] = n
            new_here = 0
            for c in cards:
                m = ID_RX.match(c["href"])
                if not m:
                    continue
                iid = m.group(1)
                rec = ilanlar.get(iid)
                if rec is None:
                    rec = {"id": iid, "link": BASE + c["href"], "ilk_gorulme": now}
                    ilanlar[iid] = rec
                    new_here += 1
                rec.update({k: v for k, v in card_fields(c).items() if v})
                rec["son_gorulme"] = now
            seen_any_new |= new_here > 0
            if new_here == 0 and n >= 3:
                break  # older pages were covered in earlier runs
            await pause()

        todo = [r for r in ilanlar.values() if not r.get("metin") and r.get("deneme", 0) < 3]
        for rec in todo:
            try:
                d = await read_detail(page, rec["link"])
                rec.update(detail_fields(d["main"], d["body"]))
                rec.pop("hata", None)
                durum["yeni"] += 1
            except Exception as e:  # noqa: BLE001
                rec["deneme"] = rec.get("deneme", 0) + 1
                rec["hata"] = f"{type(e).__name__}: {str(e)[:200]}"
                durum["hata"].append(f"{rec['id']}: {rec['hata']}")
            await pause()

        # Backfill: open ilanlar still open for application that predate the başvuru fields.
        t = today()
        old = [r for r in ilanlar.values() if r.get("metin") and "basvuru_satirlar" not in r
               and (r.get("son") or "9") >= t and r.get("deneme_b", 0) < 2]
        old.sort(key=lambda r: (not r.get("isg"), r.get("son") or "9"))
        durum["basvuru_tamamlanan"] = 0
        for rec in old[: int(os.getenv("BASVURU_BACKFILL", "60"))]:
            try:
                d = await read_detail(page, rec["link"])
                rec.update(basvuru_fields(d["main"]))
                durum["basvuru_tamamlanan"] += 1
            except Exception as e:  # noqa: BLE001
                rec["deneme_b"] = rec.get("deneme_b", 0) + 1
                durum["hata"].append(f"{rec['id']} (başvuru): {type(e).__name__}")
            await pause()

        await browser.close()

    ilanlar = prune(ilanlar)
    save("ilan_gov.json", {
        "guncelleme": now,
        # last run that read the list; the morning task measures data age from this
        "son_basarili": now if durum["ok"] else store.get("son_basarili", store.get("guncelleme", "")),
        "kaynak": LIST_URL.format(page=1),
        "durum": durum,
        "ilanlar": dict(sorted(ilanlar.items(), key=lambda kv: kv[0], reverse=True)),
    })
    isg = [r for r in ilanlar.values() if r.get("isg")]
    print(f"liste sayfası: {durum['liste_sayfa']}, yeni detay: {durum['yeni']}, "
          f"toplam: {len(ilanlar)}, İSG geçen: {len(isg)}, hata: {len(durum['hata'])}")
    return 0 if durum["ok"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
