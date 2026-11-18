# UI review checklist and acceptance record

For every prototype provide a short report with **file paths and exact evidence**.

## Static / code
- [ ] The change has no unsupported new library dependency.
- [ ] Existing ImGui/ImPlot APIs verified against vendored versions.
- [ ] Stable widget IDs across dynamic lists; proper PushID/PopID.
- [ ] No unnecessary global component abstractions.
- [ ] Theme tokens read instead of hardcoding duplicate accent/border values.
- [ ] Docking does not forcibly reset saved user arrangements.
- [ ] Domain state is not owned by a presentation-only widget.

## Interactive GUI
- [ ] Separate executable compiled and launched.
- [ ] Design Mode can select, move, resize.
- [ ] Smart layout rules preserve alignment when the viewport changes.
- [ ] Manual override is clearly marked, per-section and reversible.
- [ ] Run Mode provides live controls and plots, no overlay stealing input.
- [ ] No clipped labels, overlapping controls, bad hover/focus or unreadable units.
- [ ] Multiple windows can dock/undock and survive reload.
- [ ] UI tested at 1280×720, 1920×1080 and HiDPI if environment permits.
- [ ] Visual reference screenshots recorded, compared with approved Gallery examples.
- [ ] Keyboard navigation, popup menus, scroll handling and error/disabled states work.

## Memory and approval
- [ ] Agent-proposed styling marked draft until user confirms.
- [ ] Review lists the ambiguous design decisions requiring approval.
- [ ] User approval of example captured before Gallery promotion.
- [ ] Candidate rules are not silently promoted globally.
- [ ] Cross-app changes require explicit consent.
- [ ] Exported config and imported values round-trip.

## Result

```
Example ID:
Source branch/commit:
Design contract version:
Built (Debug/Release):
Native GUI launched (Yes/No):
Visual QA (PASS/FAIL/NOT RUN):
Interaction QA (PASS/FAIL/NOT RUN):
Screenshot paths:
Known limitations:
Approval status (draft/candidate/approved/rejected):
```
