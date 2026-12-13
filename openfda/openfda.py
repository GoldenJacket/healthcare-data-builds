"""Pull FDA drug adverse event reports (FAERS) from openFDA, clean them, load into DuckDB.

Usage: uv run python openfda.py --start 2026-09-01 --end 2026-09-30 [--max 5000] [--db openfda.duckdb]
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

API = "https://api.fda.gov/drug/event.json"
MAX_SKIP = 25000  # openFDA refuses skip beyond this; narrow the date window instead

SEX = {"1": "M", "2": "F"}
# patientonsetageunit code -> years per unit
AGE_UNIT_YEARS = {"800": 10, "801": 1, "802": 1 / 12, "803": 1 / 52, "804": 1 / 365, "805": 1 / 8760}
DRUG_ROLE = {"1": "suspect", "2": "concomitant", "3": "interacting"}


def fetch(start: date, end: date, max_records: int) -> list[dict]:
    window = f"receivedate:[{start:%Y%m%d} TO {end:%Y%m%d}]"
    key = os.environ.get("OPENFDA_API_KEY")  # optional; raises the daily rate limit
    page_size = 1000 if key else 500  # openFDA 403s limit=1000 without a key
    out = []
    while len(out) < max_records and len(out) < MAX_SKIP:
        params = {"search": window, "limit": min(page_size, max_records - len(out)), "skip": len(out)}
        if key:
            params["api_key"] = key
        try:
            with urllib.request.urlopen(f"{API}?{urllib.parse.urlencode(params)}", timeout=60) as r:
                page = json.load(r)["results"]
        except urllib.error.HTTPError as e:
            if e.code == 404:  # openFDA's way of saying "no (more) matches"
                break
            raise
        out.extend(page)
        if len(page) < params["limit"]:
            break
        time.sleep(0.25)  # stay under 240 req/min
    return out


def _date(s):
    return datetime.strptime(s, "%Y%m%d").date() if s else None


def _age_years(p):
    try:
        return round(float(p["patientonsetage"]) * AGE_UNIT_YEARS[p["patientonsetageunit"]], 2)
    except (KeyError, TypeError, ValueError):
        return None


def clean(raw: list[dict]) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Flatten raw reports into (events, drugs, reactions) rows. Dedupes on report id, last wins."""
    by_id = {r["safetyreportid"]: r for r in raw if r.get("safetyreportid")}
    events, drugs, reactions = [], [], []
    for rid, r in by_id.items():
        p = r.get("patient") or {}
        age = _age_years(p)
        if age is not None and not 0 <= age <= 120:
            age = None  # data-entry garbage
        events.append((
            rid,
            _date(r.get("receivedate")),
            r.get("serious") == "1",
            r.get("seriousnessdeath") == "1",
            SEX.get(p.get("patientsex")),
            age,
            (r.get("occurcountry") or (r.get("primarysource") or {}).get("reportercountry")),
        ))
        seen = set()
        for d in p.get("drug") or []:
            name = (d.get("medicinalproduct") or "").strip().upper()
            role = DRUG_ROLE.get(d.get("drugcharacterization"))
            if name and (name, role) not in seen:
                seen.add((name, role))
                drugs.append((rid, name, role))
        for term in {(x.get("reactionmeddrapt") or "").strip().upper() for x in p.get("reaction") or []} - {""}:
            reactions.append((rid, term))
    return events, drugs, reactions


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    report_id VARCHAR PRIMARY KEY, received DATE, serious BOOLEAN, died BOOLEAN,
    sex VARCHAR, age_years DOUBLE, country VARCHAR);
CREATE TABLE IF NOT EXISTS event_drugs (report_id VARCHAR, drug VARCHAR, role VARCHAR);
CREATE TABLE IF NOT EXISTS event_reactions (report_id VARCHAR, reaction VARCHAR);
"""


def load(con, events, drugs, reactions):
    """Idempotent upsert: re-running the same window replaces rows instead of duplicating them."""
    con.execute(SCHEMA)
    con.execute("BEGIN")
    con.execute("CREATE TEMP TABLE ids (report_id VARCHAR)")
    con.executemany("INSERT INTO ids VALUES (?)", [(e[0],) for e in events])
    for t in ("event_drugs", "event_reactions", "events"):
        con.execute(f"DELETE FROM {t} WHERE report_id IN (SELECT report_id FROM ids)")
    con.execute("DROP TABLE ids")
    if events:
        con.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)", events)
    if drugs:
        con.executemany("INSERT INTO event_drugs VALUES (?, ?, ?)", drugs)
    if reactions:
        con.executemany("INSERT INTO event_reactions VALUES (?, ?)", reactions)
    con.execute("COMMIT")


def main():
    import duckdb

    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=date.fromisoformat, required=True)
    ap.add_argument("--end", type=date.fromisoformat, required=True)
    ap.add_argument("--max", type=int, default=5000)
    ap.add_argument("--db", default="openfda.duckdb")
    a = ap.parse_args()

    raw = fetch(a.start, a.end, a.max)
    rows = clean(raw)
    with duckdb.connect(a.db) as con:
        load(con, *rows)
        total = con.execute("SELECT count(*) FROM events").fetchone()[0]
    print(f"pulled {len(raw)} -> {len(rows[0])} events, {len(rows[1])} drug rows, "
          f"{len(rows[2])} reaction rows; {total} events in {a.db}")


if __name__ == "__main__":
    main()
