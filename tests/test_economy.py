"""U.S. economy (FRED / BLS), recent graduates by major (New York Fed), S&P 500 P/E (FactSet)."""
import json
from types import SimpleNamespace

import pytest

from collector.core import CollectError
from collector.sources import college_labor as cl
from collector.sources import us_economy as ue
from collector.sources import valuation as va


# ------------------------------------------------------------------ us_economy

def _fred(rows):
    return "observation_date," + ",".join(ue.SERIES) + "\n" + "\n".join(rows) + "\n"


def _rows(skip=()):
    out = []
    for i in range(30):
        m = f"{2024 + i // 12}-{i % 12 + 1:02d}"
        cpi = "" if m in skip else f"{100 + i:.3f}"
        out.append(f"{m}-01,{cpi},{cpi},{cpi},{cpi},{200 + i:.3f},{4 + i % 3 / 10:.1f},8.0")
    return out


def test_change_needs_both_ends():
    idx = {"2025-01": 100.0, "2025-03": 102.0, "2026-01": 103.0, "2026-02": 104.0, "2026-03": 105.0}
    assert ue.change(idx, 12) == {"2026-01": 3.0, "2026-03": 2.94}       # Feb 2025 is missing
    assert ue._shift("2026-01", -1) == "2025-12" and ue._shift("2025-12", 1) == "2026-01"


def test_us_economy_from_fred_with_a_skipped_month(monkeypatch, ctx):
    monkeypatch.setattr(ue, "http_get", lambda url, **kw: SimpleNamespace(text=_fred(_rows(skip=("2025-05",)))))
    c = ctx({"since": "2025-01"})
    d = ue.collect(c)
    m = {x["key"]: x for x in d["metrics"]}
    assert list(m) == ["cpi", "core_cpi", "core_pce", "unemployment", "u6"]
    assert m["cpi"]["month"] == "2026-06" and m["cpi"]["value"] == round((129 / 117 - 1) * 100, 2)
    months = [p[0][:7] for p in m["cpi"]["points"]]
    assert "2025-05" not in months and "2026-05" not in months and months[0] == "2025-01"
    assert m["cpi"]["prev_month"] == "2026-04"                            # not May, which can't be computed
    assert m["unemployment"]["value"] == 4.2 and m["unemployment"]["mom"] is None
    assert m["core_pce"]["mom"] == round((229 / 228 - 1) * 100, 2)
    assert not c.warnings


def test_us_economy_falls_back_to_bls(monkeypatch, ctx):
    def fake(url, **kw):
        if "stlouisfed" in url:
            raise CollectError("HTTP 403")
        data = [{"year": str(2025 + i // 12), "period": f"M{i % 12 + 1:02d}", "value": str(100 + i)} for i in range(14)]
        data += [{"year": "2025", "period": "M13", "value": "1"}, {"year": "2026", "period": "M03", "value": "-"}]
        return SimpleNamespace(json=lambda: {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"data": data}]}})
    monkeypatch.setattr(ue, "http_get", fake)
    c = ctx({"since": "2025-01"})
    m = {x["key"]: x for x in ue.collect(c)["metrics"]}
    assert m["cpi"]["month"] == "2026-02" and "core_pce" not in m
    assert any("FRED" in w for w in c.warnings)
    with pytest.raises(CollectError):
        ue.parse_bls({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]})
    with pytest.raises(CollectError):
        ue.parse_fred("<html>blocked</html>")


# ------------------------------------------------------------------ college_labor

MAJORS = "Major," + ",".join(cl.COLUMNS.values()) + "\n" + "\n".join(
    [f"Major {i},{i / 10:.3f},{20 + i},50000,80000,30.5" for i in range(22)]
    + ["Computer Engineering,7.783,15.835,90000,131000,39.432", "Overall,4.211,39.35,58000,87000,39.347"]) + "\n"
TREND = "Date,Recent graduates,College graduates,NBER\n1/1/1990,3.381,2.270,0\n8/1/2026,5.427,2.776,0\n9/1/2026,5.227,,0\n"
META = json.dumps({"releaseDateInfo": "November 2, 2026", "meta": {
    "a": {"page": "Unemployment", "notes": "Figures are for 1999."},
    "b": {"page": "Outcomes by Major", "notes": "Notes: Figures are for 2024. More."}}})


def test_college_labor(monkeypatch, ctx):
    files = {"outcomes-by-major": MAJORS, "unemployment-data": TREND, "underemployment-data": TREND, "meta.json": META}

    def fake(url, **kw):
        body = next(v for k, v in files.items() if k in url)
        if isinstance(body, Exception):
            raise body
        return SimpleNamespace(content=("\ufeff" + body).encode())
    monkeypatch.setattr(cl, "http_get", fake)
    opts = {"since": "2000-01", "majors": [{"name": "computer engineering", "highlight": True}, "Data Science"]}
    c = ctx(opts)
    d = cl.collect(c)
    ce = next(m for m in d["majors"] if m["name"] == "Computer Engineering")
    assert ce == {"name": "Computer Engineering", "unemployment": 7.8, "underemployment": 15.8, "wage_early": 90000,
                  "wage_mid": 131000, "grad_degree": 39.4, "rank": 1}
    assert d["overall"]["unemployment"] == 4.2 and not any(m["name"] == "Overall" for m in d["majors"])
    assert d["featured"] == [{"name": "Computer Engineering", "highlight": True}]
    assert any("Data Science" in w for w in c.warnings)
    assert d["majors_year"] == 2024 and d["release"] == "November 2, 2026"
    assert d["trends"]["unemployment"] == {"Recent graduates": [["2026-08-01", 5.4], ["2026-09-01", 5.2]],
                                          "College graduates": [["2026-08-01", 2.8]]}
    # one file fails: its last good data stays
    files["outcomes-by-major"] = CollectError("HTTP 500")
    c = ctx(opts, previous=d)
    again = cl.collect(c)
    assert again["majors"] == d["majors"] and again["featured"] == d["featured"] and c.warnings
    with pytest.raises(CollectError):
        cl.parse_majors("Major,Something\nA,1\n")


# ------------------------------------------------------------------ valuation

REPORT = """EARNINGS INSIGHT December 18, 2026 Author's Note: published on January 8.
Valuation: The forward 12-month P/E ratio for the S&P 500 is 16.9. This P/E ratio is below the 5-year average
(19.7) and below the 10-year average (19.1). ... The forward 12-month P/E ratio for the S&P 500 is 16.9. It is also below the
forward 12-month P/E ratio of 19.0 recorded at the end of the third quarter (September 30).
The trailing 12-month P/E ratio is 22.6, which is below the 5-year average of 24.4 and below the 10-year
average of 23.7. The target price is 9,006.76, which is 25.2% above the closing price of 7,196.60."""


def test_parse_report():
    r = va.parse_report(REPORT)
    assert r == {"date": "2026-12-18", "close": 7196.6, "forward": {"value": 16.9, "avg5": 19.7, "avg10": 19.1},
                 "trailing": {"value": 22.6, "avg5": 24.4, "avg10": 23.7}}
    for bad in ("no date here", "December 18, 2026 nothing else", REPORT.replace("is 16.9", "is 169.9")):
        with pytest.raises(CollectError):
            va.parse_report(bad)
    with pytest.raises(CollectError):
        va.pdf_text(b"<html>blocked</html>")


def test_valuation_history_estimate_and_fallback(monkeypatch, ctx):
    closes = [["2026-12-16", 7100.0], ["2026-12-17", 7196.6001], ["2026-12-18", 7301.33], ["2026-12-31", 7268.57]]
    monkeypatch.setattr(va, "fetch_quote", lambda s, r: {"closes": closes})
    monkeypatch.setattr(va, "http_get", lambda *a, **k: SimpleNamespace(content=b""))
    monkeypatch.setattr(va, "pdf_text", lambda b: REPORT.replace("is 16.9", "is 17.3"))
    c = ctx({})
    d = va.collect(c)
    assert d["report"]["price_date"] == "2026-12-17"                     # the close the report quotes, not its own date
    assert d["series"]["forward"][-1] == ["2026-12-17", 17.3]            # the report wins over the seed
    assert d["series"]["trailing"][0] == ["2016-12-16", 20.8] and len(d["series"]["forward"]) > 500
    assert d["estimate"] == {"date": "2026-12-31", "forward": 17.5, "trailing": 22.8}
    c.save_histories()

    def boom(b):
        raise CollectError("blocked")
    monkeypatch.setattr(va, "pdf_text", boom)
    c = ctx({}, previous=d)
    again = va.collect(c)
    assert again["report"] == d["report"] and again["series"] == d["series"] and c.warnings
    monkeypatch.setattr(va, "fetch_quote", lambda s, r: {"closes": closes[:2]})
    assert va.collect(ctx({}, previous=d))["estimate"] is None            # nothing newer than the report
