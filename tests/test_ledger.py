"""Ledger: append-only records, fate events, filters, paging, report."""
import ledger


def test_record_and_fate_fold():
    i = ledger.record("artifact", "an idea", run="r1", cycle=1)
    ledger.set_fate(i, "translated")
    [row] = ledger.items()
    assert row["fate"] == "translated" and row["content"] == "an idea" and row["tokens"] > 0


def test_paging_keeps_total():
    for n in range(25):
        ledger.record("knot", f"knot {n}", fate="knot", cycle=n)
    page = ledger.query(kind="knot", limit=10, offset=20)
    assert page["total"] == 25 and page["count"] == 5 and page["offset"] == 20
    assert page["items"][0]["content"] == "knot 4"  # most recent first
    oldest = ledger.query(kind="knot", sort="oldest", limit=1)
    assert oldest["items"][0]["content"] == "knot 0"


def test_filters_and_fate_prefix():
    ledger.record("translation", "t1", fate="fed_model:mo_1")
    ledger.record("translation", "t2", fate="translated_unmerged")
    ledger.record("model", "m", fate="crystallized", cycle=3)
    assert ledger.query(fate="fed_model")["total"] == 1
    assert ledger.query(kind="translation")["total"] == 2
    assert ledger.query(cycle=3)["items"][0]["content"] == "m"


def test_sort_by_stake():
    ledger.record("knot", "low one", fate="knot", grades={"stake": "low"})
    ledger.record("knot", "high one", fate="knot", grades={"stake": "high"})
    assert ledger.query(kind="knot", sort="stake")["items"][0]["content"] == "high one"


def test_report_breakdown_and_compression():
    ledger.record("artifact", "a " * 50, fate="translated", run="r", cycle=1)
    ledger.record("model", "m " * 10, fate="crystallized", run="r", cycle=1)
    ledger.record("raw_response", "x " * 20, fate="truncated", run="r", cycle=1)
    rep = ledger.report(run="r")
    assert rep["fates"]["translated"]["count"] == 1 and rep["fates"]["crystallized"]["count"] == 1
    assert "truncated" not in rep["fates"] and rep["raw_kept_tokens"] > 0
    assert 0 < rep["compression_ratio"] < 1
