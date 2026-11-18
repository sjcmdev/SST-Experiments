# SemiconductorStudio UI Playground & Agent — starter kit

A **concrete specification and native C++ scaffold** extracted from the approved 2026-11-09 design interview. This ZIP is **not a production-complete UI Playground**.

## What is included

- `docs/UI_DESIGN_CONTRACT.md`: approved design decisions and open questions.
- `docs/UI_PLAYGROUND_SPEC.md`: separate native Playground with Design/Run/Gallery/Properties and explicit approval workflow.
- `docs/UI_QA_CHECKLIST.md`: measurable native QA criteria.
- `config/dark-orange.yaml`: reference theme from current Defect-Studio-mgr source.
- `memory/preferences.yaml`, `memory/decision-log.md`: user-approved vs inferred preferences.
- `.claude/agents/semiconductor-ui-designer.md`: Claude Code agent instructions.
- `.claude/skills/ui-prototype/SKILL.md`: repeatable workflow.
- `playground/`: standard-C++ responsive rectangle model with verified tests plus a native ImGui/ImPlot GUI scaffold (requires existing vendored dependencies).

## Quick start: test the layout model (no third-party dependencies)

```
cmake -S playground -B playground/build
cmake --build playground/build --config Release
ctest --test-dir playground/build --output-on-failure -C Release
```

## Native Playground scaffold

Requires local Dear ImGui **docking-enabled** sources, ImPlot, GLFW3, and OpenGL development libraries. No network downloads are done automatically.

```
cmake -S playground -B playground/build-gui \
  -DUI_PLAYGROUND_BUILD_GUI=ON \
  -DIMGUI_DIR=/path/to/imgui \
  -DIMPLOT_DIR=/path/to/implot
cmake --build playground/build-gui --config Release
```

On Windows/MSVC pass the vendor paths as Windows directories and ensure `glfw3` is available to CMake (e.g., your established package workflow). The UI executable is `ui_playground`.

**Current GUI-scaffold limits:** Theme values are currently applied in C++ from the referenced YAML baseline (runtime YAML theme loader is a future milestone). Saving an example/local default emits YAML; there is not yet an importer, undo/redo, full drag-and-drop widget tree, general flags editor or visual regression automation. The live editor has working section handles, resizing, anchors, basic property changes and real demo controls in Run Mode.

**Verification caveat:** in this response environment there were no local Dear ImGui/ImPlot/GLFW sources or a graphical display, so only third-party-independent model tests can be executed. The GUI scaffold is supplied for integration and native validation in your development environment, not asserted visually tested here.

## Copy into repos

Keep this kit in a separate working directory or repository. In Claude Code, configure its location and/or copy the `.claude` instructions to whichever repo launches the agent. Do not copy the entire kit into both apps or create hardcoded app-to-app dependencies. Avoid copying an approved widget from Gallery into production when the same code can be reused appropriately.

## Implementation priority

1. Make native GUI scaffold build/run in the actual Windows/MSVC environment.
2. Finish layout hierarchy, property editor, section drag/resize/constraints, undo/redo.
3. Add actual YAML import, migration, presets and Gallery approval control.
4. Add screenshot-based regression and native input automation.
5. Wire approved UI into SemiconductorStudio; enable docking persistence without destroying the user's saved layout.

Do not mistake example/demo state for real measurement processing.
