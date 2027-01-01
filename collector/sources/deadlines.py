"""Paper-submission deadlines for conferences, soonest first.

Sources
  ccfddl:    the community-maintained ccf-deadlines data (github.com/ccfddl/ccf-deadlines): one YAML
             file per conference with every edition's deadlines, time zone, dates and place.
             Give the file's path under conference/, e.g. DS/fpt.
  easychair: the conference's EasyChair call for papers (easychair.org/cfp/<slug>), for conferences
             ccf-deadlines doesn't track. Give the slug with {year}, e.g. "fpl{year}"; this year's and
             next year's calls are tried.

  dates:     dates typed in by hand, for calls neither of those has (or has wrong). They replace the feed's
             entries for the same year. An entry without a deadline only fills in when and where the
             conference is, next to an estimated deadline.
  page:      the conference's own web page; "Submission deadline: Jan 29, 2027" is read from it, so an
             extended deadline shows up by itself. Needs `dates` for the rest (and as the fallback).

When the next call isn't out yet, the last edition's deadline + 1 year is shown, marked as an estimate.

options:
  conferences:
    - {name: FPT, ccfddl: DS/fpt}
    - {name: FPL, easychair: "fpl{year}"}
    - {name: ARITH, easychair: "ARITH{year}", timezone: UTC+8}   # EasyChair doesn't say; AoE otherwise
    - name: RAW
      page: https://raw.necst.it/
      dates: [{year: 2027, deadline: 2027-01-29, conf_date: "June 1, 2027", place: "Seattle, USA"}]
  max_items: 30
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta, timezone

import yaml
from bs4 import BeautifulSoup

from ..core import CollectError, Context, attempt, clean_text, http_get, iso
from . import source

CCFDDL_RAW = "https://raw.githubusercontent.com/ccfddl/ccf-deadlines/main/conference/{path}.yml"
CCFDDL_SITE = "https://ccfddl.com/"
EASYCHAIR = "https://easychair.org/cfp/{slug}"
AOE = timezone(timedelta(hours=-12))


def _tz(name) -> tuple[timezone, str]:
    """'AoE' -> UTC-12; 'UTC+8' / 'UTC-7' / 'UTC' -> that offset. Unknown: AoE (the usual default)."""
    t = str(name or "AoE").strip()
    if t.upper() in ("AOE", "ANYWHERE ON EARTH", "UTC-12"):
        return AOE, "AoE"
    m = re.fullmatch(r"(?:UTC|GMT)\s*([+-]\d{1,2})?(?::?(\d{2}))?", t, re.I)
    if m:
        h = int(m.group(1) or 0)
        mins = int(m.group(2) or 0) * (1 if h >= 0 else -1)
        return timezone(timedelta(hours=h, minutes=mins)), t.upper()
    return AOE, "AoE"


def _when(text, tz) -> datetime | None:
    """'2026-06-19 23:59:59' (in tz) -> aware datetime; 'TBD' or junk -> None."""
    if not text or not re.match(r"\d{4}-\d{2}-\d{2}", str(text)):
        return None
    s = str(text).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d":
                d = d.replace(hour=23, minute=59, second=59)
            return d.replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def parse_ccfddl(text: str) -> dict:
    """Every deadline of every edition: {title, description, rank, deadlines: [...]}."""
    data = yaml.safe_load(text)
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise CollectError("unexpected ccf-deadlines file")
    c = data[0]
    out = []
    for ed in c.get("confs") or []:
        tz, tz_label = _tz(ed.get("timezone"))
        for tl in ed.get("timeline") or []:
            dl = _when(tl.get("deadline"), tz)
            if not dl:
                continue
            ab = _when(tl.get("abstract_deadline"), tz)
            out.append({"year": ed.get("year"), "deadline": dl, "abstract": ab if ab and ab < dl else None,
                        "comment": clean_text(tl.get("comment") or "") or None, "tz": tz_label,
                        "link": ed.get("link"), "conf_date": ed.get("date"), "place": ed.get("place")})
    rank = c.get("rank") or {}
    return {"title": c.get("title"), "description": c.get("description"),
            "rank": {k: v for k, v in rank.items() if v and v != "N"}, "deadlines": out}


_MONTH_DATE = r"(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}"


def parse_easychair(html: str, tz=AOE, tz_label: str = "AoE") -> dict:
    """The header of an EasyChair call for papers: title, dates/place line, website, deadlines."""
    soup = BeautifulSoup(html, "html.parser")
    parts = [clean_text(x) for x in soup.get_text("\n", strip=True).split("\n")]
    parts = [p for p in parts if p]

    def after(label):
        for i, p in enumerate(parts[:-1]):
            if p.lower() == label.lower():
                return parts[i + 1]
        return None

    title = next((p for p in parts if re.match(r"^[A-Za-z][\w-]* ?\d{4}:", p)), None)
    if not title:
        raise CollectError("EasyChair: no call-for-papers title found")
    i = parts.index(title)
    where = parts[i + 1] if i + 1 < len(parts) else ""
    if not re.search(r"\d{4}", where) and i + 2 < len(parts):
        where = f"{where}, {parts[i + 2]}"
    sub = after("Submission deadline")
    if not sub or not re.fullmatch(_MONTH_DATE, sub):
        raise CollectError("EasyChair: no submission deadline")
    ab = after("Abstract registration deadline")
    to_dt = lambda s: datetime.strptime(s, "%B %d, %Y").replace(hour=23, minute=59, second=59, tzinfo=tz)  # noqa: E731
    m = re.search(r"^(.*?),?\s*((?:January|February|March|April|May|June|July|August|September|October|November|"
                  r"December)\s+\d{1,2}(?:\s*-\s*(?:[A-Z][a-z]+\s+)?\d{1,2})?,\s*\d{4})$", where)
    # "2026 IEEE 33rd Symposium on ..." -> "IEEE Symposium on ..." (the line is shown for later editions too)
    desc = re.sub(r"\b(19|20)\d{2}\s+|\b\d+(st|nd|rd|th)\s+", "", title.split(":", 1)[1]).strip()
    return {"title": title.split(":")[0], "description": desc,
            "deadline": to_dt(sub), "abstract": to_dt(ab) if ab and re.fullmatch(_MONTH_DATE, ab) else None,
            "link": after("Conference web page"), "conf_date": m.group(2) if m else where,
            "place": m.group(1).strip(" ,") if m else None, "tz": tz_label}


_ANY_DATE = (r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*)\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})")


def parse_page(html: str, tz) -> dict:
    """"Submission deadline: Jan 29, 2027" (and the abstract deadline, if any) on a conference's own page."""
    soup = BeautifulSoup(html, "html.parser")
    for x in soup(["script", "style", "del", "s", "strike"]):     # crossed-out = the deadline before an extension
        x.decompose()
    text = clean_text(soup.get_text(" ", strip=True))

    def find(pattern):
        m = re.search(pattern + r"\s*(?:\([^)]*\))?\s*:?\s*" + _ANY_DATE, text, re.I)
        if not m:
            return None
        return datetime.strptime(f"{m.group(1)[:3].title()} {m.group(2)} {m.group(3)}", "%b %d %Y").replace(
            hour=23, minute=59, second=59, tzinfo=tz)

    dl = find(r"(?<!abstract )(?<!poster )\bsubmission (?:deadline|due)")
    if not dl:
        raise CollectError("no \"Submission deadline: <date>\" on the page")
    ab = find(r"\babstract(?: submission| registration)? (?:deadline|due)")
    return {"deadline": dl, "abstract": ab if ab and ab < dl else None}


def known_dates(c: dict, page: dict | None = None) -> tuple[list[dict], dict]:
    """A conference's hand-entered `dates`, updated from its page -> (deadlines, {year: when/where/link})."""
    out, info = [], {}
    for e in c.get("dates") or []:
        year = int(e["year"])
        tz, label = _tz(e.get("timezone") or c.get("timezone"))
        base = {"year": year, "link": e.get("link") or c.get("link") or c.get("page"),
                "conf_date": e.get("conf_date"), "place": e.get("place")}
        info[year] = base
        if not e.get("deadline"):
            continue
        dl = _when(e["deadline"], tz)
        if not dl:
            raise CollectError(f"dates: deadline should look like 2027-01-29 (got {e['deadline']!r})")
        ab = _when(e.get("abstract"), tz)
        if page and page["deadline"].year == dl.year:
            dl, ab = page["deadline"], page["abstract"] or ab
        out.append({**base, "deadline": dl, "abstract": ab if ab and ab < dl else None,
                    "comment": e.get("comment"), "tz": label})
    if page and all(d["deadline"].year < page["deadline"].year for d in out):     # the page moved on to a newer edition
        last = max(out, key=lambda d: d["year"], default=None)
        out.append({"year": last["year"] + page["deadline"].year - last["deadline"].year if last else page["deadline"].year,
                    "deadline": page["deadline"], "abstract": page["abstract"],
                    "comment": last["comment"] if last else None, "tz": _tz(c.get("timezone"))[1],
                    "link": c.get("link") or c.get("page"), "conf_date": None, "place": None})
    return out, info


def _row(name, d: dict, *, estimated=False, source_name, desc=None, rank=None) -> dict:
    return {"name": name, "description": desc, "rank": rank or {}, "year": d.get("year"),
            "deadline": iso(d["deadline"].astimezone(timezone.utc)),
            "deadline_local": d["deadline"].strftime("%Y-%m-%d"),
            "abstract": iso(d["abstract"].astimezone(timezone.utc)) if d.get("abstract") else None,
            "abstract_local": d["abstract"].strftime("%Y-%m-%d") if d.get("abstract") else None,
            "comment": d.get("comment"), "tz": d.get("tz", "AoE"), "link": d.get("link"),
            "conf_date": d.get("conf_date"), "place": d.get("place"), "estimated": estimated, "source": source_name,
            "based_on": d.get("based_on")}


def _plus_year(dt: datetime) -> datetime:
    try:
        return dt.replace(year=dt.year + 1)
    except ValueError:                    # Feb 29
        return dt.replace(year=dt.year + 1, day=28)


def next_deadlines(name: str, info: dict, now: datetime, source_name: str, where: dict | None = None) -> list[dict]:
    """Upcoming deadlines (every track) of the soonest upcoming edition, or one estimate from the last one.
    where: {year: {conf_date, place, link}} known for editions whose call isn't out."""
    dls = info["deadlines"]
    if not dls:
        raise CollectError(f"{name}: no deadlines listed")
    upcoming = [d for d in dls if d["deadline"] > now]
    if upcoming:
        first = min(upcoming, key=lambda d: d["deadline"])
        same = [d for d in upcoming if d["year"] == first["year"]]
        return [_row(name, d, source_name=source_name, desc=info.get("description"), rank=info.get("rank"))
                for d in sorted(same, key=lambda d: d["deadline"])]
    last = max(dls, key=lambda d: d["deadline"])
    est = dict(last, deadline=_plus_year(last["deadline"]),
               abstract=_plus_year(last["abstract"]) if last.get("abstract") else None,
               year=(last["year"] + 1) if isinstance(last.get("year"), int) else None, conf_date=None, place=None,
               based_on=last["deadline"].strftime("%Y-%m-%d"))
    while est["deadline"] <= now:          # skipped a year or more
        est["deadline"] = _plus_year(est["deadline"])
        est["abstract"] = _plus_year(est["abstract"]) if est.get("abstract") else None
    for k, v in ((where or {}).get(est["year"]) or {}).items():
        if v:
            est[k] = v
    return [_row(name, est, estimated=True, source_name=source_name, desc=info.get("description"),
                 rank=info.get("rank"))]


def fetch_easychair(slug_tpl: str, years: list[int], tz=AOE, tz_label: str = "AoE") -> dict:
    """Deadlines from last, this and next year's EasyChair calls. A missing or unreadable call only matters
    when none could be read. Slugs are case-sensitive and organizers vary it, so the other case is tried too."""
    deadlines, desc, errors = [], None, []
    variants = list(dict.fromkeys([slug_tpl, slug_tpl.replace("{year}", "").upper() + "{year}",
                                   slug_tpl.replace("{year}", "").lower() + "{year}"])) \
        if slug_tpl.endswith("{year}") else [slug_tpl]
    for y in years:
        for tpl in variants:
            slug = tpl.format(year=y)
            try:
                cfp = parse_easychair(http_get(EASYCHAIR.format(slug=slug), browser=True, retries=1).text, tz, tz_label)
            except CollectError as e:
                errors.append(f"{slug}: {e}")
                continue
            desc = cfp["description"]
            deadlines.append({"year": y, "deadline": cfp["deadline"], "abstract": cfp["abstract"], "comment": None,
                              "tz": cfp["tz"], "link": cfp["link"] or EASYCHAIR.format(slug=slug),
                              "conf_date": cfp["conf_date"], "place": cfp["place"]})
            break
    unreadable = [e for e in errors if "HTTP 404" not in e]
    if not deadlines:
        raise CollectError(f"no EasyChair call found ({'; '.join(errors)})")
    return {"description": desc, "rank": {}, "deadlines": deadlines, "problems": unreadable}


@source("conf_deadlines", view="deadlines")
def collect(ctx: Context) -> dict:
    o = ctx.options
    confs = o.get("conferences") or []
    if not confs:
        raise CollectError("options.conferences is required")
    now = datetime.now(timezone.utc)
    years = [ctx.today().year - 1, ctx.today().year, ctx.today().year + 1]
    prev = {}
    for r in (ctx.previous or {}).get("items", []):
        prev.setdefault(r["name"], []).append(r)
    items, ok = [], 0
    for i, c in enumerate(confs):
        name = str(c.get("name") or "").strip()
        if not name or not (c.get("ccfddl") or c.get("easychair") or c.get("dates")):
            raise CollectError(f"conferences[{i}] needs a name and ccfddl:, easychair: or dates:")
        if i:
            time.sleep(0.2)
        try:
            page = None
            if c.get("page"):
                page = attempt(ctx, f"{name} page", lambda: parse_page(
                    http_get(c["page"], browser=True, retries=1).text, _tz(c.get("timezone"))[0]))
            known, where = known_dates(c, page)
            info, src = {"deadlines": []}, "conference site"
            try:
                if c.get("ccfddl"):
                    path = str(c["ccfddl"]).strip().strip("/").removesuffix(".yml")
                    if not re.fullmatch(r"[A-Za-z]+/[\w.-]+", path):
                        raise CollectError(f"ccfddl path should look like DS/fpt (got {path!r})")
                    info = parse_ccfddl(http_get(CCFDDL_RAW.format(path=path), retries=1).text)
                    src = "ccf-deadlines"
                elif c.get("easychair"):
                    tpl = str(c["easychair"])
                    if "{year}" not in tpl:
                        raise CollectError("easychair slug needs {year}, e.g. fpl{year}")
                    info = fetch_easychair(tpl, years, *_tz(c.get("timezone")))
                    for p in info["problems"]:
                        ctx.warn(f"{name}: {p}")
                    src = "EasyChair"
            except CollectError as e:
                if not known:
                    raise
                ctx.warn(f"{name}: {e}")          # the hand-entered dates still stand
            mine = {d["year"] for d in known}
            info = {**info, "description": info.get("description") or c.get("description"),
                    "deadlines": [d for d in info["deadlines"] if d["year"] not in mine] + known}
            rows = next_deadlines(name, info, now, src, where)
            if c.get("link"):
                for r in rows:
                    r["link"] = c["link"]
            items += rows
            ok += 1
        except Exception as e:  # noqa: BLE001
            ctx.warn(f"{name}: {e}")
            items += [{**r, "stale": True} for r in prev.get(name, []) if r.get("deadline", "") > iso(now)]
    if not ok:
        raise CollectError("; ".join(ctx.warnings) or "no deadlines")
    items.sort(key=lambda r: (r["estimated"], r["deadline"]))
    return {"items": items[: int(o.get("max_items", 40))], "as_of": iso(now)}
