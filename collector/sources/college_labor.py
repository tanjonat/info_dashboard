"""How recent college graduates are doing in the job market, by major: unemployment, underemployment, pay.

Source: Federal Reserve Bank of New York, "The Labor Market for Recent College Graduates"
(newyorkfed.org/research/college-labor-market), from Census Bureau surveys. The by-major table is updated
once a year (February); the unemployment and underemployment trends every quarter.

options:
  majors:                 # shown first, in this order (names as in the New York Fed's table)
    - {name: Computer Engineering, highlight: true}
    - Computer Science
  since: 1990-01          # start of the trend charts
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime

from ..core import CollectError, Context, attempt, clean_text, http_get
from . import source

BASE = "https://www.newyorkfed.org/medialibrary/research/interactives/data/college-labor-market/"
PAGE = "https://www.newyorkfed.org/research/college-labor-market"
COLUMNS = {"unemployment": "Unemployment Rate", "underemployment": "Underemployment Rate",
           "wage_early": "Median Wage Early Career", "wage_mid": "Median Wage Mid-Career",
           "grad_degree": "Share with Graduate Degree"}
OVERALL = "Overall"


def parse_majors(text: str) -> list[dict]:
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    missing = [c for c in ["Major", *COLUMNS.values()] if c not in (rows.fieldnames or [])]
    if missing:
        raise CollectError(f"by-major table changed: no column {', '.join(missing)}")
    out = []
    for row in rows:
        m = {"name": clean_text(row["Major"])}
        for key, col in COLUMNS.items():
            try:
                m[key] = round(float(row[col].replace(",", "")), 1)
            except (AttributeError, ValueError):
                m[key] = None
        if m["name"]:
            out.append(m)
    if len(out) < 20:
        raise CollectError("by-major table looks incomplete")
    return out


def parse_trend(text: str, since: str) -> dict[str, list[list]]:
    """Date,<group>,...,NBER -> {group: [['2026-09-01', 5.2], ...]}"""
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    groups = [c for c in rows.fieldnames or [] if c not in ("Date", "NBER")]
    out: dict[str, list[list]] = {g: [] for g in groups}
    for row in rows:
        try:
            d = datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
        except (TypeError, ValueError):
            continue
        for g in groups:
            try:
                if d[:7] >= since:
                    out[g].append([d, round(float(row[g]), 1)])
            except (TypeError, ValueError):
                continue
    if not any(out.values()):
        raise CollectError("trend file is empty")
    return out


def _get(name: str) -> str:
    return http_get(BASE + name).content.decode("utf-8-sig")


@source("college_labor", view="college_labor")
def collect(ctx: Context) -> dict:
    o = ctx.options
    since = str(o.get("since", "1990-01"))[:7]
    prev = ctx.previous or {}
    table = attempt(ctx, "by-major table", lambda: parse_majors(_get("college-labor-outcomes-by-major-data.csv")))
    unemp = attempt(ctx, "unemployment trend", lambda: parse_trend(_get("college-labor-unemployment-data.csv"), since))
    under = attempt(ctx, "underemployment trend", lambda: parse_trend(_get("college-labor-underemployment-data.csv"), since))
    meta = attempt(ctx, "release notes", lambda: json.loads(_get("college-labor-chart-meta.json"))) or {}
    if not table and not unemp and not under:
        raise CollectError("; ".join(ctx.warnings))

    if table:
        overall = next((m for m in table if m["name"] == OVERALL), None)
        table = [m for m in table if m["name"] != OVERALL]
        by_rate = sorted((m for m in table if m["unemployment"] is not None), key=lambda m: -m["unemployment"])
        for m in table:                            # 1 = highest unemployment (ties share a rank)
            m["rank"] = next((i + 1 for i, x in enumerate(by_rate) if x["unemployment"] == m["unemployment"]), None)
        names = {m["name"].lower(): m["name"] for m in table}
        featured = []
        for f in o.get("majors") or []:
            f = f if isinstance(f, dict) else {"name": f}
            name = names.get(str(f.get("name", "")).lower())
            if name:
                featured.append({"name": name, "highlight": bool(f.get("highlight"))})
            else:
                ctx.warn(f"major not in the New York Fed table: {f.get('name')}")
    else:
        table, overall, featured = prev.get("majors") or [], prev.get("overall"), prev.get("featured") or []

    year = prev.get("majors_year")
    for v in (meta.get("meta") or {}).values():
        m = re.search(r"Figures are for (\d{4})", v.get("notes", "")) if v.get("page") == "Outcomes by Major" else None
        if m:
            year = int(m.group(1))
    return {"majors": table, "overall": overall, "featured": featured, "majors_year": year,
            "trends": {"unemployment": unemp or (prev.get("trends") or {}).get("unemployment") or {},
                       "underemployment": under or (prev.get("trends") or {}).get("underemployment") or {}},
            "release": meta.get("releaseDateInfo") or prev.get("release"), "url": PAGE}
