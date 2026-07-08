# Manual "select-and-redact" for missed items — Design

**Date:** 2026-07-08
**Status:** Approved (design), pending spec review

## Problem

Scrub's detector (Presidio + spaCy + custom recognizers) has high recall but is
not perfect. During review a user may notice private information the detector
missed entirely — text that is in no `finding` and therefore cannot be redacted
through the existing per-item / per-group / global policy controls.

We need a way for the reviewer to **manually select an arbitrary span of the
document and mark it for redaction** (or fake / type-tag / keep), so nothing
that was missed can slip into the downloaded file.

## Goals

- Let the user highlight arbitrary text in the review pane and add it as a
  redaction with one click.
- Support the same four policies detected items have — Fake / Black out /
  Type tag / Keep — with a user-assigned type so Fake/Tag produce the right
  kind of value.
- Manual items are visible, editable, and removable in the review panel and
  render highlighted in the document preview.
- Flow through the existing txt / docx / pdf transform machinery unchanged.

## Non-goals (YAGNI)

- No manual selection that overlaps or reaches into an existing finding —
  overlaps are rejected with a brief inline note (missed text is by definition
  outside findings, so this stays clean and avoids corrupt overlapping edits).
- No auto-clustering of manual items with each other or with detected entities;
  each manual item is independent.
- No exact live "Fake" preview for manual items — the preview shows a
  type-based placeholder (e.g. *‹fake name›*); the real Faker value is
  generated at download time. Black out and Type tag preview exactly.

## Chosen approach: stateless manual items in the transform request

Manual redactions are extra `(start, end, replacement)` edits expressed in the
same **normalized-text character coordinates** the detector already uses. They
reach the backend by riding along in the `/transform` request body, mirroring
the existing `overrides` pattern.

**Considered alternative (rejected): session-registered items.** A new endpoint
would add each manual item to the server session so its Faker value is
precomputed and it renders identically to detected items. More faithful preview,
but it mutates sessions, adds endpoints, and needs re-cluster logic. The only
advantage — exact live fake preview — applies to the least-used option on
manual items, so the extra machinery isn't worth it.

## End-to-end behavior

### 1. Selecting (frontend)

On `mouseup` inside the document preview container, if `window.getSelection()`
yields a non-empty range within the container:

- Compute the normalized `(start, end)` (see §2).
- If valid (non-empty, no overlap), show a floating popup anchored to the
  selection's bounding rect containing:
  - a primary **▉ Black out** button, and
  - a **Type ▾** dropdown listing the entity types + **Other** (default
    `Other`).
- Clicking **Black out** adds the manual item (policy `redact`, chosen type)
  and clears the selection/popup.
- Clicking outside or pressing Esc dismisses the popup without adding anything.

### 2. Offset mapping (the risky bit)

Every rendered span in the preview — plain-text runs *and* finding spans —
carries `data-s` and `data-e` attributes: its `[start, end)` char range in the
normalized `text`. Plain-text spans additionally carry `data-plain="1"` and wrap
a single text node whose content is exactly `text.slice(data-s, data-e)`
(a 1:1 mapping).

To resolve a selection endpoint to a normalized offset:

- Walk from the selection node up to the nearest ancestor element carrying
  `data-s`.
- **Plain-text span:** `offset = Number(span.dataset.s) + rangeOffsetInNode`.
- **Finding / manual span (atomic):** snap — use `data-s` for the range's start
  endpoint, `data-e` for the end endpoint.

Then `start = min(a, b)`, `end = max(a, b)`. Reject (return null) when:

- `start === end` (collapsed selection / plain click), or
- `[start, end)` overlaps any existing finding or manual item's range.

A rejected selection shows a brief inline note ("That overlaps an item that's
already handled") and adds nothing.

### 3. Managing (frontend)

Client state gains `manual`: an array of
`{ id, start, end, text, type, policy }`. `id` is a stable client-generated
integer (monotonic counter) used both as React key and as the Faker seed
(`cluster_id`) on the backend so re-transforms are stable.

- A **"Manual" group** is added to the right-hand review panel (rendered
  alongside "What was found"), each item showing its text, the same four-button
  policy control (Fake / Black out / Type tag / Keep), and a **× remove**
  control.
- Manual items render highlighted in the document preview interleaved with
  findings (merged into one list sorted by `start`): black bars for `redact`,
  the type tag for `label`, a *‹fake …›* placeholder for `fake`, dotted
  underline for `keep`.
- The **Download** button enables when there is at least one detected finding
  **or** at least one manual item (today it keys off `report.total_findings`).

### 4. Transforming (backend)

`TransformRequest` gains:

```python
class ManualItem(BaseModel):
    id: int
    start: int
    end: int
    text: str
    type: str = "OTHER"     # ENTITY_META key, or "OTHER"
    policy: str = "redact"  # fake | redact | label | keep

class TransformRequest(BaseModel):
    session_id: str
    global_policy: str = "fake"
    overrides: Dict[int, str] = {}
    manual: List[ManualItem] = []
```

For each manual item (policy != `keep`):

- Build a `Finding` with `type`, resolved `label`/`color` from `ENTITY_META`
  (falling back to a neutral label/color for `OTHER`), `start`, `end`, `text`,
  `score=1.0`, and `cluster_id = item.id` (offset into a reserved high range,
  e.g. `1_000_000 + id`, to avoid colliding with detected cluster ids used as
  Faker seeds).
- Compute `replacement_for(finding, item.policy)`. `fake_value` already returns
  `"[REDACTED]"` for unknown types, and `ENTITY_TAG.get(type, "(redacted)")`
  covers the tag fallback, so `OTHER` is handled with no new branch.
- Append `(start, end, replacement)` to `edits` (and its policy to `policies`
  for the pdf path).

Before reassembly, `edits` are **sorted by start and overlap-resolved** (drop
any edit whose start falls inside the previous edit's range) so detected and
manual edits never produce overlapping/corrupt output. This is defensive; the
frontend already prevents overlaps, but the backend must not trust that.

### 5. Type catalog

The `/analyze` response gains a `types` field so the dropdown and manual-item
colors match detected ones:

```python
"types": [
    {"type": t, "label": m["label"], "color": m["color"],
     "tag": ENTITY_TAG.get(t, "(redacted)")}
    for t, m in ENTITY_META.items()
] + [{"type": "OTHER", "label": "Other", "color": "#6b6b6b", "tag": "(redacted)"}]
```

## Files touched

- `backend/app/main.py` — `TransformRequest` + `ManualItem`, manual→edit
  merge, edit overlap-resolution, `types` in `/analyze` response.
- `backend/app/core/transform.py` — (only if a small helper is needed to build
  a `Finding` from a manual item / resolve `OTHER` label+color; may live in
  `main.py` instead).
- `frontend/index.html` — selection popup, `data-s`/`data-e` on preview spans,
  offset-mapping helper, manual-item state, "Manual" panel group, merged
  preview render, download-enable condition, manual items in the `/transform`
  body.

## Testing

- **Offset mapping:** selecting a plain word yields the exact substring;
  selection endpoints landing at span boundaries map correctly; collapsed
  selection is ignored.
- **Overlap rejection:** a selection overlapping a detected finding is refused
  with the inline note and adds nothing.
- **Per-format transform:** a manual `redact`/`fake`/`label` item is correctly
  applied in `.txt`, `.docx`, and `.pdf` outputs and does not disturb detected
  edits.
- **Stability:** re-running `/transform` with the same manual items produces the
  same fake values (seeded by `id`).
- **Download enablement:** with zero detected findings but one manual item, the
  Download button is enabled and the manual redaction lands in the output.
