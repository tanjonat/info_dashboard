"""S&P 500 trailing and forward 12-month P/E ratio.

Source: FactSet's free weekly "Earnings Insight" report (factset.com/earningsinsight, a PDF): the sentences
"The forward 12-month P/E ratio for the S&P 500 is 16.9" and "The trailing 12-month P/E ratio is 22.6", with
their 5- and 10-year averages. Every report adds one point to the stored history.

History before the first collected report comes from collector/seeds/sp500_pe.csv: weekly values read off the
10-year charts in the December 18, 2026 report (accurate to about 0.2; they reproduce FactSet's averages).

Between reports the newest point is an estimate: the earnings implied by the last report (its closing price
divided by its P/E) under the latest S&P 500 close.

options: none
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from ..core import CollectError, Context, attempt, http_get
from . import source
from .stock import fetch_quote

REPORT = "https://www.factset.com/earningsinsight"
SEED = Path(__file__).resolve().parent.parent / "seeds" / "sp500_pe.csv"
KINDS = ("forward", "trailing")
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def pdf_text(content: bytes) -> str:
    from pypdf import PdfReader
    if not content.startswith(b"%PDF"):
        raise CollectError("FactSet: the report link didn't return a PDF")
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages[:24])


def parse_report(text: str) -> dict:
    t = re.sub(r"\s+", " ", text)
    m = re.search(rf"\b((?:{_MONTHS}) \d{{1,2}}, 20\d\d)\b", t)
    if not m:
        raise CollectError("FactSet: no report date found")
    out = {"date": datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()}
    for kind, pat in (("forward", r"forward 12-month P/E ratio(?: for the S&P 500)? is (\d+\.\d)\b"),
                      ("trailing", r"trailing 12-month P/E ratio(?: for the S&P 500)? is (\d+\.\d)\b")):
        m = re.search(pat, t, re.I)
        if not m:
            if kind == "forward":
                raise CollectError("FactSet: no forward P/E in the report")
            continue
        v = float(m.group(1))
        if not 5 <= v <= 80:
            raise CollectError(f"FactSet: implausible {kind} P/E {v}")
        rest = t[m.end():m.end() + 260]
        avg = {n: re.search(rf"{n}-year average (?:of |\()(\d+\.\d)", rest) for n in (5, 10)}
        out[kind] = {"value": v, **{f"avg{n}": float(a.group(1)) if a else None for n, a in avg.items()}}
    m = re.search(r"closing price of ([\d,]+\.\d\d)", t)
    out["close"] = float(m.group(1).replace(",", "")) if m else None
    return out


def price_day(closes: list[list], report: dict) -> tuple[str, float | None]:
    """The trading day a report's P/E is based on: the close it quotes, in the week before it came out."""
    d = report["date"]
    since = (date.fromisoformat(d) - timedelta(days=7)).isoformat()
    near = [(day, c) for day, c in closes if since <= day <= d]
    for day, c in reversed(near):
        if report.get("close") and abs(c / report["close"] - 1) < 0.0002:
            return day, c
    before = [x for x in near if x[0] < d]
    return before[-1] if before else (d, report.get("close"))


@source("valuation", view="valuation")
def collect(ctx: Context) -> dict:
    hist = ctx.history()
    with SEED.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for kind in KINDS:
                if not hist.has(row["date"], kind):
                    hist.upsert(row["date"], kind, float(row[kind]))

    prev = ctx.previous or {}
    spx = attempt(ctx, "S&P 500", lambda: fetch_quote("^GSPC", "3mo")["closes"]) or []
    report = attempt(ctx, "FactSet", lambda: parse_report(pdf_text(
        http_get(REPORT, browser=True, timeout=60).content)))
    if report:
        day, close = price_day(spx, report)
        report.update(price_date=day, close=report.get("close") or close)
        for kind in KINDS:
            if report.get(kind):
                hist.upsert(day, kind, report[kind]["value"])
    else:
        report = prev.get("report")

    now = None
    if report and report.get("close") and spx and spx[-1][0] > report["price_date"]:
        day, close = spx[-1]
        now = {"date": day, **{k: round(close / report["close"] * report[k]["value"], 1)
                               for k in KINDS if report.get(k)}}
    return {"report": report, "estimate": now, "series": {k: hist.series(k) for k in KINDS},
            "url": REPORT}
