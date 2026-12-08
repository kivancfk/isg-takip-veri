"""Shared helpers for the İSG scrapers."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

TR = timezone(timedelta(hours=3))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# "iş sağlığı", "iş güvenliği", "işçi sağlığı" ... or the abbreviation İSG.
# The left boundary keeps "diş sağlığı" from matching.
ISG_RX = re.compile(
    r"(?:^|[^A-Za-zÇĞİIÖŞÜçğıiöşü])(?:iş|İş|İŞ|işçi|İşçi|İŞÇİ)\s+"
    r"(?:sağlığı|SAĞLIĞI|Sağlığı|güvenliği|GÜVENLİĞİ|Güvenliği)"
    r"|(?:^|[^A-Za-zÇĞİÖŞÜ])İSG(?:[^A-Za-zÇĞİÖŞÜ]|$)"
)

DATE_RX = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")


def now_iso() -> str:
    return datetime.now(TR).replace(microsecond=0).isoformat()


def today() -> str:
    return datetime.now(TR).date().isoformat()


def tr_date(s: str) -> str:
    """'22.12.2026' -> '2026-12-22' ('' if no date)."""
    m = DATE_RX.search(s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def isg_lines(text: str, limit: int = 12) -> list[str]:
    """Lines of the ilan text that mention İSG, trimmed for review."""
    out = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if line and ISG_RX.search(line):
            out.append(line[:400])
            if len(out) >= limit:
                break
    return out


def load(name: str, default):
    p = DATA / name
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return default


def save(name: str, obj) -> None:
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(
        json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
