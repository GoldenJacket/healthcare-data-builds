# openFDA adverse events → DuckDB

Pulls drug adverse event reports (FAERS) from the [openFDA API](https://open.fda.gov/apis/drug/event/), flattens the nested JSON into three tables and loads them into DuckDB.

```
openFDA /drug/event.json ──fetch──▶ raw JSON ──clean──▶ events / event_drugs / event_reactions ──load──▶ DuckDB
```

## Run

```bash
uv sync
uv run python openfda.py --start 2026-09-01 --end 2026-09-30 --max 3000
uv run pytest            # unit tests (offline)
LIVE=1 uv run pytest     # plus one live API check
```

Set `OPENFDA_API_KEY` (free, [get one here](https://open.fda.gov/apis/authentication/)) for bigger pages and higher rate limits. It is optional.

## Tables

| Table | Grain | Columns |
|---|---|---|
| `events` | one row per report | `report_id` (PK), `received`, `serious`, `died`, `sex`, `age_years`, `country` |
| `event_drugs` | report × drug × role | `report_id`, `drug`, `role` (suspect / concomitant / interacting) |
| `event_reactions` | report × reaction | `report_id`, `reaction` (MedDRA preferred term) |

## Cleaning rules

- Duplicate `safetyreportid`s are collapsed, and the last version wins.
- Ages are converted to years from openFDA's unit codes (decade, month, week, day, hour). Values outside 0–120 become NULL.
- Sex codes map to `M` / `F`. Unknown values become NULL.
- Drug names and reaction terms are trimmed and upper-cased. Duplicates within a report and blank values are dropped.
- Loads are idempotent: re-running a window replaces its reports instead of duplicating them.

## Limits

- openFDA caps paging at `skip` 25,000. For bigger pulls, run several narrower date windows.
- Results come back in date order, so `--max` fills from the earliest days in the window first.
- FAERS reports are unverified and don't show that a drug caused a reaction (see openFDA's disclaimer).

## Example

3,000 reports received on 2026-09-01: 52.6% serious, mean patient age 55. The most frequent suspect drug is Dupixent (449 reports).
