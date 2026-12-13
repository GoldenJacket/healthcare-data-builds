import os
from datetime import date

import duckdb
import pytest

from openfda import clean, fetch, load

RAW = [
    {
        "safetyreportid": "A", "receivedate": "20260901", "serious": "1", "seriousnessdeath": "1",
        "occurcountry": "US",
        "patient": {
            "patientsex": "2", "patientonsetage": "18", "patientonsetageunit": "802",  # 18 months
            "drug": [
                {"medicinalproduct": " aspirin ", "drugcharacterization": "1"},
                {"medicinalproduct": "ASPIRIN", "drugcharacterization": "1"},  # dup
                {"medicinalproduct": "", "drugcharacterization": "2"},  # blank
            ],
            "reaction": [{"reactionmeddrapt": "Nausea"}, {"reactionmeddrapt": "NAUSEA"}],
        },
    },
    {"safetyreportid": "B", "receivedate": "20260902", "serious": "2",
     "patient": {"patientonsetage": "999", "patientonsetageunit": "801"}},  # bad age, no drugs
    {"safetyreportid": "B", "receivedate": "20260903", "serious": "2", "patient": {}},  # newer dup of B
    {"receivedate": "20260904"},  # no id -> dropped
]


def test_clean():
    events, drugs, reactions = clean(RAW)
    by_id = {e[0]: e for e in events}
    assert set(by_id) == {"A", "B"}
    assert by_id["A"] == ("A", date(2026, 9, 1), True, True, "F", 1.5, "US")
    assert by_id["B"][1] == date(2026, 9, 3) and by_id["B"][5] is None
    assert drugs == [("A", "ASPIRIN", "suspect")]
    assert reactions == [("A", "NAUSEA")]


def test_load_is_idempotent():
    con = duckdb.connect()
    rows = clean(RAW)
    load(con, *rows)
    load(con, *rows)
    counts = [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("events", "event_drugs", "event_reactions")]
    assert counts == [2, 1, 1]


@pytest.mark.skipif(not os.environ.get("LIVE"), reason="hits the real API; set LIVE=1")
def test_live_fetch():
    raw = fetch(date(2026, 9, 1), date(2026, 9, 2), 5)
    assert len(raw) == 5 and all("safetyreportid" in r for r in raw)
