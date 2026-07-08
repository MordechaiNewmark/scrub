from app.core.transform import resolve_edit_overlaps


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
