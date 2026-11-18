# SemiconductorStudio — UI Design Contract

**Version:** 2.3 (working contract)  
**Date:** 2026-11-09  
**Scope:** Visual language, agent workflow, UI Playground, and human approval  
**Status:** Requirements recorded; prototype not yet approved.

## 1. Purpose

Build a coherent, compact, attractive and somewhat minimalist native desktop UI, without building an unnecessary application-wide widget framework. The primary deliverable of the UI design process is a **running interactive prototype** in a separate native UI Playground, not screenshots, static mockups, or generated HTML.

SemiconductorStudio and Defect-Studio are independent applications. Their shared design language is primarily **theme configuration, documented conventions, examples, and approval memory**, not necessarily shared widget source code. Complex domain-specific plot or Origin-like spreadsheet systems may be separate dedicated projects.

## 2. APPROVED decisions

| ID | Topic | Approved rule |
|----|-------|---------------|
| D01 | Product | SemiconductorStudio is separate from Defect-Studio, with a common visual language. |
| D02 | Domain focus | Measurement analysis and fitting. |
| D03 | Docking | Unrestricted Dear ImGui docking; multiple independent plot windows. |
| D04 | Initial application workspace | Blank canvas on first start; the user arranges windows. Preserve subsequent user layouts. |
| D05 | Data navigation | Both project/sample/measurement hierarchy and a file browser are supported. |
| D06 | Fit parameters/results | Tabular parameter editor; preserve fit history and enable comparison. These are domain rules, not universal UI layout rules. |
| D07 | Density | Compact / Engineering: dense, efficient, no excess whitespace. |
| D08 | Geometry | Subtle Rounded: reference radii roughly 6 px frames and 8 px windows. Central theme values, not hardcoded per widget. |
| D09 | Color | Dark Orange derived from Defect-Studio; Balanced Orange Accent for selection, active tabs, important actions, and some indicators. |
| D10 | Surfaces | Subtle Borders and low-contrast surface differentiation; stronger focus, selected or error indication. |
| D11 | UI composition | Component types, panel organization and icon-vs-text choices are determined by feature specifications, not globally fixed. |
| D12 | Prototyping | Native UI Playground first; real interactive application integration **after explicit approval**. |
| D13 | Feedback | Both written comments and marked-up screenshots. |
| D14 | Learning | Preserve approved concrete examples and infer candidate preferences; candidates are not automatically global rules. |
| D15 | Cross-app memory | One common preference memory with application/context scope; transferring app-specific rules requires approval. |
| D16 | Variants | One strong prototype by default; 2–3 runnable alternatives when decisions are materially ambiguous. |
| D17 | Regression | Agent must test visual and interactive regression, and escalate meaningful changes to approved UI. |
| D18 | Playground spaces | Sandbox for drafts; Gallery for approved components, windows, and realistic demos. |
| D19 | Executable | Playground is a **separate native executable**, not an application mode or browser UI. |
| D20 | Visual tuning | Per-section graphical property inspector: appearance, flags, sizing, padding, etc.; live updates. |
| D21 | Editing | Design Mode supports mouse movement and resizing with intelligent layout, snapping/constraints, responsiveness, and **explicit override**. |
| D22 | Testing | Run Mode uses real Dear ImGui/ImPlot controls; demos must behave like normal applications. |
| D23 | Export | User can save presets, approve context-specific defaults, and export configuration to target app. |
| D24 | Quality gate | Automatic visual/interaction review before user acceptance; coherent, attractive, minimal, and uncluttered. |
| D25 | Abstractions | Prefer direct Dear ImGui and existing code; factor shared components only when their behavior genuinely repeats. |

## 3. Visual character and baseline theme

- **Compact** means efficient information density, **not** tiny illegible text.
- **Minimalist** means few decorative separators/cards/badges, not reduced scientific functionality.
- Colors: mostly neutral dark warm surfaces and text; orange is a controlled signal.
- Sizing: consistent alignment, clear affordances, and enough hit-area for accurate manipulation.
- Graphs and tables are content first: labels, units, numerical precision, contrast, and meaningful selection states.
- Typography remains **OPEN**: previous B+C (technical hierarchy + numeric/data-first formatting) was a proposal, not a selected option.
- Icon family, default fonts, DPI targets, and exact spacing scale remain **OPEN**.
- Numbers from `config/dark-orange.yaml` are a **baseline from an existing Defect-Studio theme**, not final approved values for every widget.

## 4. Separation of concerns

**Design system**: theme tokens, interaction conventions, approval examples and rules.  
**UI Playground**: editable live prototypes, demos, visual property inspector, presets, export.  
**UI agent**: code-aware constructor, self-reviewer, interprets feedback and manages design memory.  
**Production applications**: native domain logic and approved UI only.  
**Specialized projects**: advanced Origin-like plot/worksheet machinery, if needed.

Do not impose universal tab/accordion/list or button-with-icon policies; choose them based on the specific feature prompt. Do not automatically replace functional complexity with decorative minimalism.

## 5. Prototype / approval / integration protocol

1. Read the latest contract, theme, preference memory, and closest examples.
2. Inspect affected source code and identify actual C++/ImGui/ImPlot versions and existing architecture.
3. Implement a runnable **Sandbox** prototype; create alternatives only when useful.
4. Run build, functional checks, and visual QA. If GUI could not be launched, label **VISUAL QA NOT RUN** rather than claiming success.
5. User tests actual live prototype and submits written/annotated-image feedback.
6. Correct prototype and repeat as needed.
7. On **explicit user approval**, register the example in Gallery; record confirmed local/context preference and suggested generalizations separately.
8. Only then integrate approved code/config into SemiconductorStudio; test again in context.
9. Promote a candidate preference to cross-app/global standard **only with explicit approval**.
10. Preserve traceability: source commit, example ID, settings version, test evidence and related decision IDs.

## 6. User-approval states

- `draft`: agent-authored; no authority as design standard.
- `candidate`: inferred from feedback; use as weak hint only.
- `approved_local`: applies only to named example/component.
- `approved_context`: applies to a named class of situations or named application.
- `approved_global`: explicit across-project rule.
- `rejected`: do not re-propose without material new evidence or user request.
- `superseded`: historical; replaced by a newer approved decision.

## 7. Precedence and conflicts

1. Explicit requirements in the **current feature prompt**.
2. Explicit user approvals for that feature.
3. Approved context/application preferences.
4. Approved global visual rules.
5. Reference examples and candidate preferences.
6. Agent's proposal / general UX heuristics.

When a feature prompt contradicts a global rule, honor that feature's explicit request while **not silently changing the global rule**. Ask for confirmation only for consequential missing decisions, and after showing a runnable proposal if possible.

## 8. Non-negotiable technical safeguards

- Docking and user layout persistence must not be silently reset at each launch.
- Separate **Design Mode** interactions (drag/resize/select) from **Run Mode** interactions (actual edit/plot/fit actions).
- The preview and app must not implement two incompatible versions of the same approved behavior.
- Save/export operations must be versioned, path-safe, parseable and support round-trip validation.
- No live production modification, merge or push without user authorization.
- If native GUI automation cannot be run, disclose the limitation; compile/test results alone are not visual verification.

## 9. Source baseline (verified 2026-11-09)

- `SirJamesClarkMaxwell/Defect-Studio-mgr` branch `task/109-phonon-workspace`: `install/users/default/config/themes/dark-orange.yaml`, `AGENTS.md`, `docs/work/project/HANDOFF.md`.
- `SirJamesClarkMaxwell/SemiconductorStudio` branch `main`: `JFMApp/App/App.cpp` currently sets `io.IniFilename = nullptr`, so native ImGui layout persistence needs explicit redesign; it also constructs an initial dock layout programmatically.
- Do not assume these refs stay latest; inspect fresh repository history before implementation.

## 10. Open decisions (not blockers for prototype)

Fonts/Greek/math glyph support; icon set; keyboard shortcut schema; default DPI profiles; edit-mode selection behavior; reusable composite code promotion threshold; YAML import/export adapter in target applications; screenshot golden approval/update mechanism.
