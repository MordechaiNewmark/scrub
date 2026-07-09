# Manual Select-and-Redact Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a reviewer highlight arbitrary text the detector missed and mark it for redaction (Fake / Black out / Type tag / Keep), flowing through the existing txt/docx/pdf transform machinery.

**Architecture:** Manual redactions are extra `(start, end, replacement)` edits in the same normalized-text coordinates the detector uses. They ride along in the `/transform` request body (stateless — sessions stay immutable). The backend converts each to a `Finding`, applies the chosen policy via the existing `replacement_for`, and merges into the edit list with overlap resolution. The frontend (single inline-Babel HTML file) adds a select→popup interaction, a "Manual redactions" panel group, and merged preview rendering.

**Tech Stack:** FastAPI + Pydantic (backend), Faker/Presidio (existing), React 18 via inline Babel (frontend, no build step, no Node), pytest (new, backend only), Playwright (frontend verification against the running server).

## Global Constraints

- Fully local, in-memory. No new network calls, no new persisted state beyond the existing `outputs/` mirror. (spec: Goals)
- Frontend stays a single self-contained `frontend/index.html` — no build tooling, no Node, no new CDN deps. (run.ps1 copies it to `backend/static/`.)
- Manual items reach the backend **only** via the `/transform` body — no new endpoints, no session mutation. (spec: Chosen approach)
- Manual selections overlapping an existing finding or manual item are **rejected** with an inline note, never merged. (spec: Non-goals)
- No exact live "Fake" preview for manual items — show a `‹fake …›` placeholder; real value is generated at download. (spec: Non-goals)
- Manual `OTHER` type falls back to `[REDACTED]` (fake/redact) and `(redacted)` (tag) — no new branch needed; `fake_value` and `ENTITY_TAG.get(...)` already cover it. (spec: §4)
- Finding dataclass field order is `type, label, color, start, end, text, score, cluster_id`. Construct with keyword args.
- Run backend tests with the venv python: `backend/.venv/Scripts/python.exe -m pytest ...`.

---

### Task 1: Backend test scaffolding + edit overlap resolver

**Files:**
- Create: `backend/requirements-dev.txt`
- Create: `backend/conftest.py`
- Create: `backend/tests/__init__.py`
- Create: `backend/tests/test_edits.py`
- Modify: `backend/app/core/transform.py`

**Interfaces:**
- Produces: `resolve_edit_overlaps(entries: list[tuple[int,int,str,str]]) -> list[tuple[int,int,str,str]]` — each entry is `(start, end, replacement, policy)`; returns entries sorted by start with overlaps dropped (earliest-start, then longest-span wins).

- [ ] **Step 1: Add the dev dependency and install pytest**

Create `backend/requirements-dev.txt`:

```
pytest==8.3.4
```

Run: `backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt`
Expected: pytest installs successfully.

- [ ] **Step 2: Make `backend/` importable in tests**

Create empty file `backend/conftest.py`:

```python
# Presence of this file puts backend/ on sys.path so tests can `import app...`.
```

Create empty file `backend/tests/__init__.py` (no content).

- [ ] **Step 3: Write the failing test**

Create `backend/tests/test_edits.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it fails**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -v`
Expected: FAIL with `ImportError: cannot import name 'resolve_edit_overlaps'`.

- [ ] **Step 5: Implement `resolve_edit_overlaps`**

In `backend/app/core/transform.py`, append at the end of the file:

```python
def resolve_edit_overlaps(entries):
    """
    Given (start, end, replacement, policy) tuples, drop overlaps so the
    format adapters never receive corrupting, overlapping edits. Earliest
    start wins; on a tie the longer span wins. Defensive: the frontend already
    prevents overlaps, but the backend must not trust that.
    """
    entries = sorted(entries, key=lambda e: (e[0], -(e[1] - e[0])))
    out = []
    last_end = -1
    for e in entries:
        if e[0] >= last_end:
            out.append(e)
            last_end = e[1]
    return out
```

- [ ] **Step 6: Run test to verify it passes**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -v`
Expected: PASS (2 passed).

- [ ] **Step 7: Commit**

```bash
git add backend/requirements-dev.txt backend/conftest.py backend/tests/__init__.py backend/tests/test_edits.py backend/app/core/transform.py
git commit -m "feat: add edit overlap resolver + backend test scaffolding"
```

---

### Task 2: Build a Finding from a manual item

**Files:**
- Modify: `backend/app/core/transform.py`
- Modify: `backend/tests/test_edits.py`

**Interfaces:**
- Consumes: `Finding`, `ENTITY_META`, `ENTITY_TAG` from `app.core.detect`.
- Produces: `build_manual_finding(item: dict) -> Finding` — `item` has keys `id:int, start:int, end:int, text:str, type:str`. Resolves `label`/`color` from `ENTITY_META` (falling back to a neutral "Other"/grey for unknown types), sets `score=1.0` and `cluster_id = 1_000_000 + id` (reserved range so manual Faker seeds never collide with detected cluster ids).

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_edits.py`:

```python
from app.core.transform import build_manual_finding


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -k manual_finding -v`
Expected: FAIL with `ImportError: cannot import name 'build_manual_finding'`.

- [ ] **Step 3: Implement `build_manual_finding`**

In `backend/app/core/transform.py`, change the import line near the top:

```python
from .detect import Finding, ENTITY_TAG
```

to:

```python
from .detect import Finding, ENTITY_TAG, ENTITY_META
```

Then append at the end of the file:

```python
# Manual items get cluster ids in a reserved high range so their Faker seeds
# never collide with detected clusters (which count up from 0).
_MANUAL_CLUSTER_BASE = 1_000_000
_OTHER_META = {"label": "Other", "color": "#6b6b6b"}


def build_manual_finding(item) -> Finding:
    """Convert a manual-redaction dict from the transform request into a Finding."""
    etype = item.get("type") or "OTHER"
    meta = ENTITY_META.get(etype, _OTHER_META)
    return Finding(
        type=etype,
        label=meta["label"],
        color=meta["color"],
        start=int(item["start"]),
        end=int(item["end"]),
        text=item["text"],
        score=1.0,
        cluster_id=_MANUAL_CLUSTER_BASE + int(item["id"]),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -k manual_finding -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/transform.py backend/tests/test_edits.py
git commit -m "feat: build Finding from manual redaction item"
```

---

### Task 3: Unified `build_edits` (detected + manual)

**Files:**
- Modify: `backend/app/core/transform.py`
- Modify: `backend/tests/test_edits.py`

**Interfaces:**
- Consumes: `resolve_edit_overlaps`, `build_manual_finding`, `replacement_for` (existing).
- Produces: `build_edits(findings, global_policy: str, overrides: dict, manual: list) -> list[tuple[int,int,str,str]]` — returns resolved `(start, end, replacement, policy)` entries for every detected finding (policy = `overrides.get(cluster_id, global_policy)`) and every manual item (policy = `item["policy"]`), skipping any whose policy is `"keep"`.

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_edits.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -k build_edits -v`
Expected: FAIL with `ImportError: cannot import name 'build_edits'`.

- [ ] **Step 3: Implement `build_edits`**

In `backend/app/core/transform.py`, append at the end of the file:

```python
def build_edits(findings, global_policy, overrides, manual):
    """
    Assemble resolved (start, end, replacement, policy) entries for both
    detected findings and manual redaction items. Overrides map cluster_id ->
    policy; anything not overridden uses global_policy. 'keep' is skipped.
    """
    entries = []
    for f in findings:
        pol = overrides.get(f.cluster_id, global_policy)
        if pol == "keep":
            continue
        entries.append((f.start, f.end, replacement_for(f, pol), pol))

    for item in manual:
        pol = item.get("policy", "redact")
        if pol == "keep":
            continue
        mf = build_manual_finding(item)
        entries.append((mf.start, mf.end, replacement_for(mf, pol), pol))

    return resolve_edit_overlaps(entries)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_edits.py -v`
Expected: PASS (all tests in the file).

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/transform.py backend/tests/test_edits.py
git commit -m "feat: unified build_edits for detected + manual redactions"
```

---

### Task 4: Entity type catalog for the frontend dropdown

**Files:**
- Modify: `backend/app/core/detect.py`
- Create: `backend/tests/test_catalog.py`

**Interfaces:**
- Produces: `entity_type_catalog() -> list[dict]` in `detect.py` — one `{"type","label","color","tag"}` per entry in `ENTITY_META`, plus a trailing `{"type":"OTHER","label":"Other","color":"#6b6b6b","tag":"(redacted)"}`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_catalog.py`:

```python
from app.core.detect import entity_type_catalog, ENTITY_META


def test_catalog_covers_all_entity_meta_plus_other():
    cat = entity_type_catalog()
    types = [c["type"] for c in cat]
    for t in ENTITY_META:
        assert t in types
    assert types[-1] == "OTHER"
    person = next(c for c in cat if c["type"] == "PERSON")
    assert person["label"] == "Name"
    assert person["tag"] == "(name)"
    assert set(cat[0].keys()) == {"type", "label", "color", "tag"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_catalog.py -v`
Expected: FAIL with `ImportError: cannot import name 'entity_type_catalog'`.

- [ ] **Step 3: Implement `entity_type_catalog`**

In `backend/app/core/detect.py`, append at the end of the file:

```python
def entity_type_catalog():
    """Type catalog for the UI: detected types + a generic OTHER bucket."""
    cat = [
        {"type": t, "label": m["label"], "color": m["color"],
         "tag": ENTITY_TAG.get(t, "(redacted)")}
        for t, m in ENTITY_META.items()
    ]
    cat.append({"type": "OTHER", "label": "Other",
                "color": "#6b6b6b", "tag": "(redacted)"})
    return cat
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_catalog.py -v`
Expected: PASS (1 passed).

- [ ] **Step 5: Expose the catalog in the `/analyze` response**

In `backend/app/main.py`, update the import:

```python
from .core.detect import detect, ENTITY_META, ENTITY_TAG
```

to:

```python
from .core.detect import detect, ENTITY_META, ENTITY_TAG, entity_type_catalog
```

Then, in the `analyze` function's return statement, add a `"types"` key:

```python
    return {
        "session_id": sid,
        "text": text,
        "findings": [f.to_dict() for f in findings],
        "clusters": sorted(clusters.values(), key=lambda c: c["type"]),
        "report": report,
        "types": entity_type_catalog(),
    }
```

- [ ] **Step 6: Commit**

```bash
git add backend/app/core/detect.py backend/tests/test_catalog.py backend/app/main.py
git commit -m "feat: expose entity type catalog in /analyze response"
```

---

### Task 5: Accept `manual` items in `/transform`

**Files:**
- Modify: `backend/app/main.py`

**Interfaces:**
- Consumes: `build_edits` from `app.core.transform`.
- Produces: `/transform` now accepts `manual: List[ManualItem]` and applies both detected and manual edits.

- [ ] **Step 1: Import `build_edits`**

In `backend/app/main.py`, update the transform import:

```python
from .core.transform import cluster, replacement_for, fake_value
```

to:

```python
from .core.transform import cluster, replacement_for, fake_value, build_edits
```

- [ ] **Step 2: Add the `ManualItem` model and extend `TransformRequest`**

In `backend/app/main.py`, replace the `TransformRequest` class:

```python
class TransformRequest(BaseModel):
    session_id: str
    global_policy: str = "fake"          # fake | redact | keep
    overrides: Dict[int, str] = {}       # cluster_id -> policy
```

with:

```python
class ManualItem(BaseModel):
    id: int
    start: int
    end: int
    text: str
    type: str = "OTHER"                  # ENTITY_META key, or OTHER
    policy: str = "redact"               # fake | redact | label | keep


class TransformRequest(BaseModel):
    session_id: str
    global_policy: str = "fake"          # fake | redact | keep
    overrides: Dict[int, str] = {}       # cluster_id -> policy
    manual: List[ManualItem] = []        # user-selected spans missed by detection
```

- [ ] **Step 3: Replace the edit-building block with `build_edits`**

In `backend/app/main.py`, inside `transform`, replace this block:

```python
    findings = sess["findings"]
    text = sess["text"]
    kind = sess["kind"]

    def policy_for(cid: int) -> str:
        return req.overrides.get(cid, req.global_policy)

    # Build edits = (start, end, replacement) for everything not 'keep'.
    edits = []
    policies = []
    for f in findings:
        pol = policy_for(f.cluster_id)
        if pol == "keep":
            continue
        edits.append((f.start, f.end, replacement_for(f, pol)))
        policies.append(pol)
```

with:

```python
    findings = sess["findings"]
    text = sess["text"]
    kind = sess["kind"]

    # Detected findings + manual items -> resolved (start, end, replacement,
    # policy) entries, overlaps dropped so adapters get clean edits.
    entries = build_edits(
        findings, req.global_policy, req.overrides,
        [m.model_dump() for m in req.manual],
    )
    edits = [(s, e, r) for (s, e, r, _p) in entries]
    policies = [p for (_s, _e, _r, p) in entries]
```

- [ ] **Step 4: Verify the whole backend suite still passes**

Run: `backend/.venv/Scripts/python.exe -m pytest backend/tests/ -v`
Expected: PASS (all tests from Tasks 1–4).

- [ ] **Step 5: Smoke-test the endpoint import (no spaCy load)**

Run: `backend/.venv/Scripts/python.exe -c "import app.main; print('ok', 'manual' in app.main.TransformRequest.model_fields)"`
(Run from `backend/`, or set the working dir so `app` imports.)
Expected: prints `ok True`.

- [ ] **Step 6: Commit**

```bash
git add backend/app/main.py
git commit -m "feat: accept manual redaction items in /transform"
```

---

### Task 6: Frontend rendering plumbing

**Files:**
- Modify: `frontend/index.html`

**Interfaces:**
- Produces: preview spans carry `data-s`/`data-e` (and `data-plain="1"` on plain-text runs); the preview container carries `data-preview="1"`; `manual` state array exists and is merged into the preview; `/transform` body includes `manual`; Download enables when there are detected findings **or** manual items.
- Consumes (later, Task 7): `manual`, `setManual`, `manualId`, `data.types`.

> Note: `frontend/index.html` is copied to `backend/static/index.html` by `run.ps1`. During verification, either run `run.ps1` (which re-copies) or ensure the server serves the edited file. The Playwright checks below assume the server at `http://localhost:8000` is serving the current `index.html`.

- [ ] **Step 1: Add manual-related state**

In `frontend/index.html`, find (near line 62-65):

```javascript
  const [outputs,setOutputs]=useState([]);
  const [pasted,setPasted]=useState("");
  const fileInput=useRef(null);
```

Replace with:

```javascript
  const [outputs,setOutputs]=useState([]);
  const [pasted,setPasted]=useState("");
  const [manual,setManual]=useState([]);     // {id,start,end,text,type,policy}
  const [sel,setSel]=useState(null);          // active selection popup (Task 7)
  const [selType,setSelType]=useState("OTHER");
  const fileInput=useRef(null);
  const manualId=useRef(1);
  const previewRef=useRef(null);
```

- [ ] **Step 2: Reset manual state on new upload**

In `frontend/index.html`, find (in `upload`, ~line 97):

```javascript
      setData(j); setOverrides({}); setGlobalPolicy("fake"); setSavedPath(""); setUnresolved(0); setOpenGroups({}); setStage("review");
```

Replace with:

```javascript
      setData(j); setOverrides({}); setGlobalPolicy("fake"); setSavedPath(""); setUnresolved(0); setOpenGroups({}); setManual([]); setSel(null); setStage("review");
```

- [ ] **Step 3: Send manual items in the transform request**

In `frontend/index.html`, find (in `download`, ~line 110):

```javascript
        body:JSON.stringify({session_id:data.session_id,global_policy:globalPolicy,overrides}),
```

Replace with:

```javascript
        body:JSON.stringify({session_id:data.session_id,global_policy:globalPolicy,overrides,manual}),
```

- [ ] **Step 4: Replace the preview builder to merge findings + manual and emit offset attributes**

In `frontend/index.html`, replace the entire `preview` `useMemo` block (currently ~lines 128-150, from `const preview=useMemo(()=>{` through `},[data,overrides,globalPolicy]);`) with:

```javascript
  // Build highlighted preview from text + detected findings + manual items.
  // Every span carries data-s/data-e (its char range in the normalized text);
  // plain-text runs also carry data-plain so selection can map back to offsets.
  const preview=useMemo(()=>{
    if(!data) return null;
    const {text,findings,clusters,types}=data;
    const cmap={}; clusters.forEach(c=>cmap[c.cluster_id]=c);
    const tmap={}; (types||[]).forEach(t=>tmap[t.type]=t);
    const items=[
      ...findings.map((f,i)=>({kind:"finding",obj:f,key:"f"+i})),
      ...manual.map((m)=>({kind:"manual",obj:m,key:"m"+m.id})),
    ].sort((a,b)=>a.obj.start-b.obj.start);
    const out=[]; let cursor=0;
    items.forEach((it)=>{
      const o=it.obj;
      if(o.start>cursor) out.push(<span key={"t"+it.key} data-s={cursor} data-e={o.start} data-plain="1">{text.slice(cursor,o.start)}</span>);
      let content,style,titleTxt;
      if(it.kind==="finding"){
        const pol=policyFor(o.cluster_id); const c=cmap[o.cluster_id];
        if(pol==="redact"){content="█".repeat(Math.max(4,o.text.length));
          style={background:"#1a1a1a",color:"#1a1a1a",borderRadius:3,padding:"0 2px"};}
        else if(pol==="fake"){content=c.fake_preview;
          style={background:o.color+"22",color:o.color,borderBottom:`2px solid ${o.color}`,borderRadius:2,padding:"0 1px"};}
        else if(pol==="label"){content=c.tag;
          style={background:o.color+"18",color:o.color,fontStyle:"italic",border:`1px dashed ${o.color}66`,borderRadius:3,padding:"0 4px"};}
        else{content=o.text; style={background:o.color+"12",borderBottom:`1px dotted ${o.color}88`,borderRadius:2};}
        titleTxt=`${o.label} · ${Math.round(o.score*100)}% confident → ${pol}`;
      } else {
        const t=tmap[o.type]||{color:"#6b6b6b",label:"Other",tag:"(redacted)"};
        const pol=o.policy;
        if(pol==="redact"){content="█".repeat(Math.max(4,o.text.length));
          style={background:"#1a1a1a",color:"#1a1a1a",borderRadius:3,padding:"0 2px"};}
        else if(pol==="fake"){content=`‹fake ${t.label.toLowerCase()}›`;
          style={background:t.color+"22",color:t.color,borderBottom:`2px solid ${t.color}`,borderRadius:2,padding:"0 1px",fontStyle:"italic"};}
        else if(pol==="label"){content=t.tag;
          style={background:t.color+"18",color:t.color,fontStyle:"italic",border:`1px dashed ${t.color}66`,borderRadius:3,padding:"0 4px"};}
        else{content=o.text; style={background:t.color+"12",borderBottom:`1px dotted ${t.color}88`,borderRadius:2};}
        titleTxt=`Manual (${t.label}) → ${pol}`;
      }
      out.push(<span key={"s"+it.key} data-s={o.start} data-e={o.end} style={style} title={titleTxt}>{content}</span>);
      cursor=o.end;
    });
    if(cursor<text.length) out.push(<span key="te" data-s={cursor} data-e={text.length} data-plain="1">{text.slice(cursor)}</span>);
    return out;
  },[data,overrides,globalPolicy,manual]);
```

- [ ] **Step 5: Tag the preview container and enable Download for manual-only cases**

In `frontend/index.html`, find the preview container div (~lines 251-254):

```javascript
          <div style={{background:"#fff",border:"1px solid #e0d9c8",borderRadius:8,padding:"42px 50px",
            fontSize:15.5,lineHeight:1.95,whiteSpace:"pre-wrap",boxShadow:"0 1px 4px rgba(0,0,0,.04)"}}>
            {preview}
          </div>
```

Replace with:

```javascript
          <div ref={previewRef} data-preview="1" style={{background:"#fff",border:"1px solid #e0d9c8",borderRadius:8,padding:"42px 50px",
            fontSize:15.5,lineHeight:1.95,whiteSpace:"pre-wrap",boxShadow:"0 1px 4px rgba(0,0,0,.04)"}}>
            {preview}
          </div>
```

Then find the Download button (~lines 259-264) and update its `disabled` and `background` to consider manual items. Replace:

```javascript
          <button className="btn" onClick={download} disabled={busy||report.total_findings===0}
            style={{flexShrink:0,background:(busy||report.total_findings===0)?"#c4bba5":"var(--teal)",
```

with:

```javascript
          <button className="btn" onClick={download} disabled={busy||(report.total_findings===0&&manual.length===0)}
            style={{flexShrink:0,background:(busy||(report.total_findings===0&&manual.length===0))?"#c4bba5":"var(--teal)",
```

- [ ] **Step 6: Verify no regressions with a Playwright check**

Ensure the server is running (`.\run.ps1` copies `frontend/index.html` to `static/` and serves at `http://localhost:8000`).

Create `scratchpad/verify_task6.py` (use your scratchpad dir) — the sample lives in the outer repo folder:

```python
from playwright.sync_api import sync_playwright
SAMPLE = r"C:\Users\Mordechai Newmark\Documents\Repos\scrub\sample.txt"
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_context(viewport={"width":1400,"height":900}).new_page()
    errs=[]; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto("http://localhost:8000")
    pg.wait_for_selector("text=Drop a document here")
    pg.set_input_files("input[type=file]", SAMPLE)
    pg.wait_for_selector("text=Do this to everything", timeout=60000)
    pg.wait_for_timeout(400)
    n = pg.eval_on_selector_all('[data-preview] span[data-s]', "els => els.length")
    print("spans with data-s:", n, "| page errors:", errs)
    assert n > 0 and not errs, "expected offset attributes and no errors"
    print("TASK6 PASS")
    b.close()
```

Run: `backend/.venv/Scripts/python.exe scratchpad/verify_task6.py`
Expected: prints `TASK6 PASS`.

- [ ] **Step 7: Commit**

```bash
git add frontend/index.html
git commit -m "feat: preview offset attributes + manual state plumbing"
```

---

### Task 7: Selection popup, offset mapping, and manual panel

**Files:**
- Modify: `frontend/index.html`

**Interfaces:**
- Consumes: `previewRef`, `manual`, `setManual`, `manualId`, `sel`, `setSel`, `selType`, `setSelType`, `data.types`, `data.text`, `data.findings`.
- Produces: user-facing select→popup redaction, a "Manual redactions" panel group with per-item policy + remove, and overlap rejection.

- [ ] **Step 1: Add offset mapping + selection handlers**

In `frontend/index.html`, find `const policyFor=(cid)=>overrides[cid]??globalPolicy;` (~line 84) and insert immediately AFTER it:

```javascript

  // Map a selection endpoint (DOM node + offset) to a char offset in the
  // normalized text. Plain-text spans map 1:1; atomic finding/manual spans
  // snap to their start (range start) or end (range end).
  function offsetOf(node,offset,which){
    let el = node.nodeType===3 ? node.parentElement : node;
    while(el && !el.dataset.s) el=el.parentElement;
    if(!el) return null;
    const s=+el.dataset.s, e=+el.dataset.e;
    if(el.dataset.plain) return s+offset;
    return which==="start" ? s : e;
  }

  function onPreviewMouseUp(){
    const selo=window.getSelection();
    if(!selo||selo.rangeCount===0||selo.isCollapsed){ setSel(null); return; }
    const r=selo.getRangeAt(0);
    const cont=previewRef.current;
    if(!cont||!cont.contains(r.commonAncestorContainer)){ setSel(null); return; }
    const a=offsetOf(r.startContainer,r.startOffset,"start");
    const b=offsetOf(r.endContainer,r.endOffset,"end");
    if(a==null||b==null){ setSel(null); return; }
    const start=Math.min(a,b), end=Math.max(a,b);
    if(start>=end){ setSel(null); return; }
    // Reject overlaps with any detected finding or existing manual item.
    const hit=[...data.findings,...manual].some(x=>start<x.end && end>x.start);
    if(hit){ setErr("That overlaps an item that's already handled."); setSel(null); return; }
    setErr("");
    setSelType("OTHER");
    setSel({start,end,text:data.text.slice(start,end),rect:r.getBoundingClientRect()});
  }

  function addManual(){
    if(!sel) return;
    const id=manualId.current++;
    setManual(m=>[...m,{id,start:sel.start,end:sel.end,text:sel.text,type:selType,policy:"redact"}]);
    setSel(null);
    window.getSelection().removeAllRanges();
  }
```

- [ ] **Step 2: Wire the mouseup handler onto the preview container**

In `frontend/index.html`, find the preview container div opening tag (edited in Task 6):

```javascript
          <div ref={previewRef} data-preview="1" style={{background:"#fff",border:"1px solid #e0d9c8",borderRadius:8,padding:"42px 50px",
```

Replace with:

```javascript
          <div ref={previewRef} data-preview="1" onMouseUp={onPreviewMouseUp} style={{background:"#fff",border:"1px solid #e0d9c8",borderRadius:8,padding:"42px 50px",
```

- [ ] **Step 3: Render the floating popup**

In `frontend/index.html`, find the outermost review-return opening (~line 212):

```javascript
  return (
    <div>
      <Header onLogoClick={goHome} onReset={goHome}/>
```

Replace with:

```javascript
  return (
    <div>
      <Header onLogoClick={goHome} onReset={goHome}/>
      {sel&&(
        <div data-popup="1" onMouseDown={e=>e.preventDefault()}
          style={{position:"fixed",left:Math.min(sel.rect.left,window.innerWidth-260),top:sel.rect.bottom+6,zIndex:50,
            background:"#fff",border:"1px solid var(--line)",borderRadius:8,boxShadow:"0 4px 14px rgba(0,0,0,.15)",
            padding:8,display:"flex",alignItems:"center",gap:8}}>
          <button className="btn" data-manual-add="1" onClick={addManual}
            style={{background:"#1a1a1a",color:"#fff",padding:"7px 12px",borderRadius:6,fontSize:12.5,fontWeight:600}}>
            ▉ Black out
          </button>
          <label style={{fontSize:11.5,color:"var(--muted)"}}>Type:</label>
          <select value={selType} onChange={e=>setSelType(e.target.value)}
            style={{fontFamily:"inherit",fontSize:12,padding:"5px 6px",border:"1px solid var(--line)",borderRadius:5,background:"#fff"}}>
            {(data.types||[]).map(t=>(<option key={t.type} value={t.type}>{t.label}</option>))}
          </select>
        </div>
      )}
```

> `onMouseDown preventDefault` keeps the text selection alive while the popup is clicked. The `data-popup` / `data-manual-add` attributes exist for verification.

- [ ] **Step 4: Render the "Manual redactions" panel group**

In `frontend/index.html`, find the end of the "What was found" block — the closing of the groups container just before the error line (~lines 360-363):

```javascript
            {clusters.length===0&&<div style={{fontSize:14,color:"#a89f8a",fontStyle:"italic",textAlign:"center",padding:"24px 0"}}>No private information detected.</div>}
          </div>

          {err&&<div style={{marginTop:10,fontSize:12.5,color:"#9a3b3b",flexShrink:0}}>{err}</div>}
```

Replace with:

```javascript
            {clusters.length===0&&<div style={{fontSize:14,color:"#a89f8a",fontStyle:"italic",textAlign:"center",padding:"24px 0"}}>No private information detected.</div>}
          </div>

          {manual.length>0&&<div style={{flexShrink:0,marginTop:10}}>
            <Label>Manual redactions ({manual.length})</Label>
            {manual.map(m=>{
              const t=(data.types||[]).find(x=>x.type===m.type)||{color:"#6b6b6b",label:"Other"};
              return (
                <div key={m.id} style={{border:"1px solid #e6dfce",borderRadius:7,padding:"10px 12px",marginBottom:8,background:"#fff"}}>
                  <div style={{display:"flex",alignItems:"center",gap:8,marginBottom:6}}>
                    <span style={{width:8,height:8,borderRadius:"50%",background:t.color}}/>
                    <span style={{fontSize:11,textTransform:"uppercase",letterSpacing:.5,color:t.color,fontWeight:700}}>{t.label}</span>
                    <span className="btn" title="Remove" onClick={()=>setManual(list=>list.filter(x=>x.id!==m.id))}
                      style={{marginLeft:"auto",fontSize:15,color:"#a89f8a",lineHeight:1}}>×</span>
                  </div>
                  <div className="mono" style={{fontSize:13,marginBottom:8,wordBreak:"break-all"}}>{m.text}</div>
                  <div style={{display:"flex",gap:4}}>
                    {[["fake","Fake"],["redact","Black out"],["label","Type"],["keep","Keep"]].map(([k,l])=>(
                      <div key={k} className="seg" onClick={()=>setManual(list=>list.map(x=>x.id===m.id?{...x,policy:k}:x))}
                        style={{flex:1,textAlign:"center",padding:"5px 2px",fontSize:11,borderRadius:5,
                          border:"1px solid "+(m.policy===k?t.color:"#e0d9c8"),
                          background:m.policy===k?t.color+"18":"#fff",
                          color:m.policy===k?t.color:"#8a8478",fontWeight:m.policy===k?700:400}}>{l}</div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>}

          {err&&<div style={{marginTop:10,fontSize:12.5,color:"#9a3b3b",flexShrink:0}}>{err}</div>}
```

- [ ] **Step 5: End-to-end Playwright verification**

Ensure the server is running the current `index.html` (re-run `.\run.ps1` if needed).

Create `scratchpad/verify_task7.py`:

```python
from playwright.sync_api import sync_playwright
SAMPLE = r"C:\Users\Mordechai Newmark\Documents\Repos\scrub\sample.txt"

SELECT_WORD_JS = """(word) => {
  const root = document.querySelector('[data-preview]');
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = w.nextNode())) { if (node.textContent.includes(word)) break; }
  if (!node) return false;
  const i = node.textContent.indexOf(word);
  const r = document.createRange();
  r.setStart(node, i); r.setEnd(node, i + word.length);
  const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
  node.parentElement.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
  return true;
}"""

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_context(viewport={"width":1400,"height":900}).new_page()
    errs=[]; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto("http://localhost:8000")
    pg.wait_for_selector("text=Drop a document here")
    pg.set_input_files("input[type=file]", SAMPLE)
    pg.wait_for_selector("text=Do this to everything", timeout=60000)
    pg.wait_for_timeout(400)

    # --- overlap rejection: 'James' is a detected PERSON -> no popup, shows note
    assert pg.evaluate(SELECT_WORD_JS, "James")
    pg.wait_for_timeout(200)
    assert pg.query_selector('[data-popup]') is None, "popup should not open over a finding"
    assert pg.query_selector("text=already handled"), "expected overlap note"

    # --- happy path: 'agreement' is not detected -> popup -> black out
    assert pg.evaluate(SELECT_WORD_JS, "agreement")
    pg.wait_for_selector('[data-manual-add]', timeout=3000)
    pg.click('[data-manual-add]')
    pg.wait_for_selector("text=Manual redactions (1)", timeout=3000)
    bars = pg.eval_on_selector_all('[data-preview] span', "els => els.filter(e=>e.textContent.includes('█')).length")
    assert bars > 0, "expected a black bar in the preview"

    # --- download and confirm the saved output redacted the manual span
    pg.click("text=Download cleaned document")
    pg.wait_for_timeout(1500)
    outs = pg.request.get("http://localhost:8000/api/outputs").json()
    newest = outs[0]["name"]
    body = pg.request.get(f"http://localhost:8000/api/outputs/{newest}").text()
    assert "[REDACTED]" in body, "manual redaction should appear as [REDACTED]"
    assert "agreement" not in body, "the manually redacted word should be gone"
    assert not errs, f"page errors: {errs}"
    print("TASK7 PASS")
    b.close()
```

Run: `backend/.venv/Scripts/python.exe scratchpad/verify_task7.py`
Expected: prints `TASK7 PASS`.

> If `agreement` turns out to be detected (unlikely — it's a common noun), swap it for another clearly non-PII token that appears in `sample.txt`, e.g. `information`.

- [ ] **Step 6: Commit**

```bash
git add frontend/index.html
git commit -m "feat: manual select-and-redact popup + panel"
```

---

## Self-Review

**Spec coverage:**
- Select→popup interaction — Task 7 (popup with Black out + Type dropdown). ✓
- Offset mapping via data-s/data-e, snap on findings — Task 6 (attributes) + Task 7 (`offsetOf`). ✓
- Overlap rejection with inline note — Task 7 (`onPreviewMouseUp` hit check). ✓
- Full policy choice per manual item + remove — Task 7 (panel group). ✓
- User-assigned type; Fake/Tag meaningful; OTHER fallback — Task 2 (`build_manual_finding`) + Task 4 (catalog) + Task 7 (dropdown). ✓
- Placeholder fake preview (`‹fake …›`) — Task 6 (manual branch of preview). ✓
- Stateless transport in `/transform` body — Task 5. ✓
- Backend edit merge + overlap resolution across formats — Tasks 1/3/5 (`resolve_edit_overlaps`, `build_edits`). ✓
- `types` in `/analyze` — Task 4. ✓
- Download enabled for manual-only case — Task 6. ✓
- Per-format transform unchanged (txt/docx/pdf) — Task 5 keeps the `edits`/`policies` shape the adapters already consume. ✓

**Placeholder scan:** No TBD/TODO; every code step shows full code. ✓

**Type consistency:** `resolve_edit_overlaps`/`build_edits`/`build_manual_finding` signatures match across Tasks 1–5; frontend `manual` item shape `{id,start,end,text,type,policy}` is identical in state (Task 6), request body (Task 6), popup add (Task 7), and backend `ManualItem` (Task 5). Preview span attributes `data-s`/`data-e`/`data-plain` produced in Task 6 are the exact ones read by `offsetOf` in Task 7. ✓
