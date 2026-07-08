from app.core.transform import resolve_edit_overlaps
from app.core.transform import build_manual_finding


def test_non_overlapping_entries_sorted_by_start():
    entries = [
        (10, 15, "[REDACTED]", "redact"),
        (0, 5, "Bob", "fake"),
    ]
    out = resolve_edit_overlaps(entries)
    assert [e[0] for e in out] == [0, 10]
    assert out[0][2] == "Bob"


def test_overlapping_entry_dropped_longest_wins():
    # A shorter entry starting inside the longer one is dropped.
    entries = [
        (0, 10, "LONG", "redact"),
        (3, 6, "short", "redact"),
    ]
    out = resolve_edit_overlaps(entries)
    assert len(out) == 1
    assert out[0] == (0, 10, "LONG", "redact")


def test_build_manual_finding_known_type():
    f = build_manual_finding(
        {"id": 2, "start": 5, "end": 12, "text": "Jane Doe", "type": "PERSON"}
    )
    assert f.type == "PERSON"
    assert f.label == "Name"
    assert f.start == 5 and f.end == 12
    assert f.text == "Jane Doe"
    assert f.score == 1.0
    assert f.cluster_id == 1_000_002


def test_build_manual_finding_other_type_falls_back():
    f = build_manual_finding(
        {"id": 0, "start": 0, "end": 4, "text": "acme", "type": "OTHER"}
    )
    assert f.type == "OTHER"
    assert f.label == "Other"
    assert f.color  # some non-empty color string
    assert f.cluster_id == 1_000_000


from app.core.detect import Finding
from app.core.transform import build_edits


def _finding(start, end, text, cid, etype="PERSON", label="Name"):
    return Finding(type=etype, label=label, color="#000",
                   start=start, end=end, text=text, score=0.9, cluster_id=cid)


def test_build_edits_detected_respects_overrides_and_keep():
    findings = [_finding(0, 3, "Bob", 0), _finding(10, 13, "Sue", 1)]
    entries = build_edits(findings, "redact", {1: "keep"}, [])
    # cluster 1 kept -> only cluster 0 emitted
    assert len(entries) == 1
    assert entries[0][0] == 0 and entries[0][3] == "redact"
    assert entries[0][2] == "[REDACTED]"


def test_build_edits_includes_manual_redact():
    manual = [{"id": 1, "start": 20, "end": 25, "text": "acme",
               "type": "OTHER", "policy": "redact"}]
    entries = build_edits([], "fake", {}, manual)
    assert entries == [(20, 25, "[REDACTED]", "redact")]


def test_build_edits_manual_keep_skipped():
    manual = [{"id": 1, "start": 20, "end": 25, "text": "acme",
               "type": "OTHER", "policy": "keep"}]
    assert build_edits([], "fake", {}, manual) == []


def test_build_edits_manual_fake_is_stable_by_id():
    manual = [{"id": 5, "start": 0, "end": 8, "text": "Jane Doe",
               "type": "PERSON", "policy": "fake"}]
    a = build_edits([], "fake", {}, manual)
    b = build_edits([], "fake", {}, manual)
    assert a == b            # same id -> same fake value across calls
    assert a[0][2] != "Jane Doe"
