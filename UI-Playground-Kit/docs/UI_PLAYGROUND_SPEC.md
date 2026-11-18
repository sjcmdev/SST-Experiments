# UI Playground — executable product specification

**Version 1.0 — implementation target**  
**Target:** C++23 (or C++20-compatible MVP), Dear ImGui docking, ImPlot, GLFW/OpenGL.  
**Form:** separate executable, independent of Defect-Studio and SemiconductorStudio.

## 1. Core jobs

1. **Explore:** launch a real interactive Demo Gallery featuring ImGui/ImPlot demos plus realistic scientific scenarios.
2. **Design:** visually arrange/resize native UI sections in a sandbox with safe smart constraints.
3. **Tune:** edit design properties and native flags through a per-section Inspector with immediate preview.
4. **Run:** use the same scene as a normal application, with working inputs, tables, menus and plots.
5. **Approve:** user approves a version and records chosen decisions.
6. **Export:** serialize appearance and layout; agent integrates the approved implementation into the target native application.

The Playground is NOT a generic full-featured designer that can serialize arbitrary imperative C++ logic. Layout/state/theme can be exported declaratively; complex control behavior remains C++ implemented and reviewed by an agent.

## 2. UI composition

- **Launcher/menu:** open Sandbox, Gallery, Native ImGui Demo, ImPlot Demo, property presets, save/load, review.
- **Sandbox Canvas:** one or more preview windows/sections. New sessions have realistic templates, not a featureless empty screen.
- **Elements/Hierarchy:** optional tree of section IDs, nesting and parent relationships.
- **Properties:** one window for current selection. Editors for common tokens, layout rules, widget/state properties and relevant ImGui flags.
- **Run Mode:** live inputs/tables/plot controls, interactive settings and data; design handles hidden.
- **Gallery:** approved real examples and official library demos; categorized, searchable, runnable and inspectable.
- **QA Report:** build/test status, clipping, contrast, overlap, DPI/layout test summary, screenshot comparison, manual verification notes.
- **Approval Panel:** show agent-authored decisions, accept/reject/adjust; distinguish candidate from approved memory.

All windows use native docking. Playground's persistent layout is separate from SemiconductorStudio's first-run empty workspace.

## 3. Visual editor: intelligent responsive layout

### Minimum hierarchy

`Workspace -> Window -> Section -> Group -> Widget`.

A minimal MVP may begin with `Window -> Section` only; this is **explicitly a limited preview**, not a claim that drag-editing arbitrary ImGui widget trees is solved.

### Section properties

- stable unique ID; semantic label; widget/demo type;
- parent ID; order index; visibility;
- logical rect (x, y, width, height) in DPI-independent units for editable geometry;
- horizontal and vertical anchors: left/top, right/bottom, stretch, proportional or auto;
- min/max size; preferred size; margins; padding; alignment; spacing;
- `snap_to_grid` and `smart_align`; explicit `override_constraints`;
- native flags and style overrides, with theme inheritance when unspecified;
- demo-state schema: values, validation states, enabled/disabled, selection.

### Editing interactions

- Click selects a section; drag its handle to move; drag edge/corner grips to resize.
- Default snap grid and peer-edge alignment guides. Optional Shift/Alt modifier bypasses snapping for precision.
- On move/resize commit, update section layout constraints, not only transient pixel positions.
- Resize the host window and check constraints: min sizes, anchoring, stretch and overflow behavior.
- A visible **Override constraints** toggle permits intentionally absolute/nonresponsive placement; record it as a local exception.
- Support undo/redo of move, resize, flag and property changes (required by MVP acceptance; in scaffold this is a later milestone).
- Locked and hidden sections cannot accidentally be moved.
- Avoid silently rewriting approved global theme values during per-section tuning.

### Design vs Run

- **Design Mode:** selection handles and layout edits take mouse precedence; scientific widgets may show simulated content.
- **Run Mode:** exactly the regular Dear ImGui/ImPlot widgets accept input, mouse wheel, sorting, filtering, context menus, legends and plots.
- Toggle without app restart or recompilation. Preview must use the same layout model in both modes.

## 4. Property editor

Panels are generated from *properties actually supported by the selected element*. No giant UI with irrelevant flags.

General: ID, kind, name, visibility, disabled, tooltip.  
Layout: position/size, anchors, stretch, min/max, alignment, spacing, grid, snap, override.  
Appearance: inherited global tokens; local background/text/border/accent; frame/window rounding; padding; item spacing.  
Behavior: only flags valid for this ImGui element, e.g. table flags on tables and window flags on windows.  
States: normal/hover/active/focus/disabled/error previews where meaningful.

Every value shows its source: `theme default`, `context preset`, `local override` or `runtime`. Provide `Reset to theme` and `Save local preset`.

## 5. Gallery and examples

- Official `ImGui::ShowDemoWindow` and `ImPlot::ShowDemoWindow` (when linked).
- Real demos: input fields, numeric control variations, status states, edit/selection, tab/accordion, data table with sorting/scrolling, multiple independent plots and right-click plot menus.
- Small simulation of real scientific workflow, using synthetic data only: open measurement, inspect parameters, change fit settings and preview a curve.
- Every approved gallery item has an immutable example ID and links to source/config, approval date and relevant user decisions.
- Keep rejected examples in history, not main Gallery; never overwrite approved reference without version increment.

## 6. Config persistence & transfer

Recommended independent documents:

- `theme.yaml`: foundational Dark Orange tokens; never implicitly rewritten by section editors.
- `scene.yaml`: concrete sections and layout constraints, versioned schema.
- `preset.yaml`: optional local/context defaults for selected component classes.
- `approval.yaml`: approval event, user scope, related decision and example IDs.
- `manifest.yaml`: source revision, ImGui/ImPlot version, validation, source build and export status.

**Export is two-phase:** (a) write reviewed declarative config and a source manifest, (b) agent adapts behavior + loads config in production C++ **after user approval**. It is not magical code generation from arbitrary GUI drag coordinates.

The config reader must support round-trip equality for known fields, schema migrations on breaking updates, YAML validation, and atomic save (temp file + replace) before claiming production-ready. The starter code is intentionally not that production-ready subsystem.

## 7. Review and acceptance criteria

Automated structural checks:
- No offscreen or negative-sized controls in common viewport sizes (minimum suggested checks 1280x720, 1920x1080; DPI 100%, 150%, 200%).
- No overlapping unrelated clickable controls; no truncated mandatory labels/units; preserved minimum sizes.
- Contrast tested for normal text and disabled/error semantics.
- Stable widget IDs and selections across resizing.
- Docking and independent plot windows work and persist appropriately.
- Run Mode edit vs Design Mode drag never conflict.
- Serialization loads and writes equivalent settings, with no silent dropped flags.
- All approval and global-promotion operations require explicit action.

Native GUI checks:
- Open all representative demos, use them and test shortcuts, tables, plot zoom/pan, context menus, docking, tooltips.
- Record before/after screenshots and visual diffs for approved examples.
- Report tests with precise `PASS`, `FAIL`, or `NOT RUN`; do not report 'tested' based on screenshots alone.

Human checks:
- Compact, coherent, attractive, restrained accents/borders.
- No unnecessary decorations, panels or abstractions.
- Approved workflow matches behavior in SemiconductorStudio after integration.

## 8. Proposed modules (small, not a new ImGui framework)

```
playground/
  src/
    main.cpp             # Window/backend + docking + example chooser
    LayoutModel.hpp/.cpp # Small section geometry + constraints, no Dear ImGui dependency
    ...                  # Later: SandboxView, PropertiesView, Gallery, Persistence, QA
  tests/
    layout_tests.cpp
```

Existing Dear ImGui/ImPlot demos can be linked rather than reimplemented. Advanced data tables/plots should be reused from their own specialist projects once available. Do not put application domain logic into `LayoutModel`.

## 9. Implementation milestones

**M0 / scaffolding:** separate native executable; Dark Orange baseline; docking; Sandbox/Inspector/Gallery panes; builtin demos. Core geometry tests.  
**M1 / real design editing:** draggable and resizable sections; snapping and anchoring, constraints and overrides; undo/redo; Design/Run.  
**M2 / persistence:** YAML config read/write, presets, defaults, import/export; source manifest.  
**M3 / approvals:** Gallery promotion, explicit acceptance event and durable cross-app preference memory.  
**M4 / QA:** UI test automation and screenshot baseline/diff per window state, resolutions and DPI.  
**M5 / integration:** use approved settings/behavior in SemiconductorStudio; preserve blank initial workspace and dock persistence.

Each milestone is complete only after a demonstrably launched native build and visual inspection, not merely a successful compilation.
