# Edge Onset Energy Flexibility — Implementation Plan

## Problem

Currently, during EELS model fitting, the edge onset energies are **rigidly fixed** to the exspy database values. The code in [`build_model()`](../eels_app/core/quantification.py:141), [`fit_roi()`](../eels_app/core/quantification.py:589), and [`fit_roi_maps()`](../eels_app/core/quantification.py:486) creates models via `hl.add_elements()` + `hl.create_model()` but **never** touches `edge.onset_energy.free` — it defaults to `False`.

This means: if the experimental energy calibration is slightly off (even after ZLP correction), the model peaks are systematically shifted vs. the data. The user reports this particularly for the S edge.

## Solution

Add an **optional** feature to free edge onset energies during fitting, with a configurable tolerance window (δ in eV). The edge is allowed to shift within `database_onset ± δ`.

---

## Architecture Overview

```mermaid
graph TB
    subgraph GUI["quant_tab.py — GUI Controls"]
        CHK["QCheckBox: Kantenenergien freigeben"]
        SPIN["QDoubleSpinBox: ± eV Spielraum"]
    end

    subgraph CORE["quantification.py — Core Logic"]
        BUILD["build_model()"]
        ROI["fit_roi()"]
        ROIM["fit_roi_maps()"]
        FREE_EDGES["_free_edge_onsets(model, delta)"]
    end

    CHK --> BUILD
    SPIN --> BUILD
    CHK --> ROI
    SPIN --> ROI
    CHK --> ROIM
    SPIN --> ROIM

    BUILD --> FREE_EDGES
    ROI --> FREE_EDGES
    ROIM --> FREE_EDGES

    subgraph EDGE["exspy EELSCLEdge API"]
        ONSET["edge.onset_energy.free = True"]
        LOW["edge.onset_energy.bnd_low = db_value - delta"]
        HIGH["edge.onset_energy.bnd_high = db_value + delta"]
    end

    FREE_EDGES --> ONSET
    FREE_EDGES --> LOW
    FREE_EDGES --> HIGH
```

---

## Step-by-Step Implementation

### Step 1: Add `_free_edge_onsets()` helper in [`quantification.py`](../eels_app/core/quantification.py)

New function that iterates all EELSCLEdge components of a model and frees their onset energies:

```python
def _free_edge_onsets(model, delta: float) -> None:
    """Allow edge onset energies to float within ±delta eV of their database value."""
    for comp in model:
        if (hasattr(comp, "element") and hasattr(comp, "subshell")
                and not getattr(comp, "isbackground", False)
                and getattr(comp, "active", True)):
            try:
                onset = comp.onset_energy
                db_value = onset.value  # current database value
                onset.free = True
                onset.bnd_low = db_value - delta
                onset.bnd_high = db_value + delta
            except Exception:
                pass  # some components may not have onset_energy
```

**File:** [`eels_app/core/quantification.py`](../eels_app/core/quantification.py), near [`_edge_components`](../eels_app/core/quantification.py:728)

---

### Step 2: Add `free_edge_onsets` parameter to `build_model()`

Add parameter `free_edge_onsets: Optional[float] = None` (None/0 = edges fixed, value > 0 = delta in eV).

After model creation and fine structure setup, call `_free_edge_onsets(model, delta)`:

```python
def build_model(
    session, elements, gos="dft", fit_ranges=None,
    fine_structure=True, use_low_loss=True,
    free_edge_onsets: Optional[float] = None,   # NEW
) -> Any:
    # ... existing code ...
    
    if free_edge_onsets and free_edge_onsets > 0:
        _free_edge_onsets(model, free_edge_onsets)
    
    session.model = model
    # ... rest unchanged ...
```

---

### Step 3: Add `free_edge_onsets` to `fit_roi()` and `fit_roi_maps()`

Same pattern: add `free_edge_onsets: Optional[float] = None` parameter. After `hl.create_model()`, before the fit call:

```python
    model = hl.create_model(low_loss=ll, GOS=gos)
    # ... signal_range setup ...
    if fine_structure:
        model.enable_fine_structure()
    
    if free_edge_onsets and free_edge_onsets > 0:      # NEW
        _free_edge_onsets(model, free_edge_onsets)      # NEW
    
    # ... fit call ...
```

---

### Step 4: Persist setting in `session.quant_params`

In [`quant_tab.py`](../eels_app/ui/quant_tab.py:544), add to the `quant_params` dict:

```python
self.session.quant_params = {
    # ... existing ...
    "free_edge_onsets": self.spin_onset_delta.value() if self.chk_free_onsets.isChecked() else None,
}
```

This ensures the setting is reproducible across restores.

---

### Step 5: Add GUI controls in [`quant_tab.py`](../eels_app/ui/quant_tab.py)

Add inside the "3. Modell" `QGroupBox` (after the `chk_fine` row, around line 184):

| Widget | Type | Default | Tooltip |
|--------|------|---------|---------|
| `chk_free_onsets` | `QCheckBox` | Unchecked | "Erlaubt den Kantenenergien, sich während des Fits innerhalb des Spielraums zu verschieben. Nützlich bei ungenauer Energiekalibrierung (z. B. S-Kante erscheint zu früh)." |
| `spin_onset_delta` | `QDoubleSpinBox` | 3.0 eV, range 0.1–20.0, step 0.5 | "Maximale Verschiebung ±δ eV von der Datenbank-Energie." |

The spinbox should be disabled (greyed out) when the checkbox is unchecked.

Layout: one row with checkbox + spinbox + "eV" label.

---

### Step 6: Wire `_build_model()` in [`quant_tab.py`](../eels_app/ui/quant_tab.py:510)

Read the new settings and pass them to `build_model()`:

```python
delta = self.spin_onset_delta.value() if self.chk_free_onsets.isChecked() else None

qt.build_model(self.session, all_elements, gos=gos, fit_ranges=fr,
               fine_structure=fine, use_low_loss=use_ll,
               free_edge_onsets=delta)
```

Also pass to `fit_roi()` calls in ROI-related methods (need to locate those in `quant_tab.py` — see the ROI fitting code paths).

---

### Step 7: Wire ROI-fit calls

Search for all calls to `qt.fit_roi()` and `qt.fit_roi_maps()` in the codebase and add the `free_edge_onsets` parameter where the user's chosen settings are available.

---

## Data Flow

```mermaid
sequenceDiagram
    participant User
    participant GUI as quant_tab.py
    participant Core as quantification.py
    participant exspy

    User->>GUI: Check "Kantenenergien freigeben" + delta=3.0 eV
    User->>GUI: Click "Modell erstellen"
    GUI->>Core: build_model(free_edge_onsets=3.0)
    Core->>exspy: hl.add_elements() + hl.create_model()
    Core->>Core: _free_edge_onsets(model, delta=3.0)
    Core->>exspy: for each edge: onset_energy.free=True, bnd_low=db-3, bnd_high=db+3
    Core-->>GUI: model ready
    User->>GUI: Click "Fit starten"
    GUI->>Core: fit_model() or fit_explicit()
    Note over exspy: smart_fit now also optimizes onset_energy for each edge
    exspy-->>Core: fitted model with shifted edges
    Core-->>GUI: maps / composition
```

---

## Edge Cases & Considerations

| Concern | Handling |
|---------|----------|
| Delta = 0 or None | Edges stay fixed (backward compatible default) |
| Fine structure enabled | Onset still needs to align the edge start; freeing it may help with misaligned fine structure. Works with `enable_fine_structure()`. |
| Very large delta | Spinbox max 20 eV prevents unreasonable shifts |
| Model restore | `quant_params["free_edge_onsets"]` is saved/restored; `_build_model` re-applies the setting |
| fit_explicit mode | Unchanged — edges are already disabled/re-enabled; onset_energy remains free if set in build_model |
| Per-element control | Not in scope for this iteration; a global delta is sufficient as a first step |

---

## Summary

A single new helper function `_free_edge_onsets()` plus a `free_edge_onsets` parameter threaded through `build_model()`, `fit_roi()`, and `fit_roi_maps()`, controlled by a checkbox + spinbox in the GUI. Default off, fully backward compatible.
