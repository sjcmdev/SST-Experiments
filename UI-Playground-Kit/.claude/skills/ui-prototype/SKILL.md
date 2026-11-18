---
name: ui-prototype
summary: Implement, run, review, approve and remember native Dear ImGui prototypes using the UI Playground.
---

# /ui-prototype workflow

1. Load UI contract, Playground spec, memory, and the closest Gallery example.
2. Parse feature task; record specified decisions and where design judgment is needed.
3. Build a native Playground prototype using existing ImGui and ImPlot sources.
4. Enable per-section Properties editor and smart responsive Design Mode editing.
5. Build and launch, run automated checks and interact with the UI; record screenshot evidence.
6. Show the runnable solution and request the user's feedback/approval.
7. Apply written/annotated-image feedback. After explicit approval, save a Gallery version and memory records with scope.
8. Integrate approved code/config in production only with the user's authorization.
9. Re-test production and provide a precise QA report.

**Never:** globalize a single approval, assume compilation proves GUI quality, or introduce a full widget framework to support ordinary tables/buttons.
