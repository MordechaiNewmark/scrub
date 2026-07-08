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
