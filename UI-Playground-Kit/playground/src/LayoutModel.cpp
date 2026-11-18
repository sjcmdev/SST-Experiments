#include "LayoutModel.hpp"
#include <cmath>

namespace uipg {
namespace {
float Positive(float v, float fallback) noexcept { return std::isfinite(v) && v >= 0.0f ? v : fallback; }
float AxisValue(Anchor anchor, float canvasSize, float start, float end, float ratio,
                float ownSize) noexcept {
  switch (anchor) {
    case Anchor::Start: return start;
    case Anchor::End: return canvasSize - end - ownSize;
    case Anchor::Stretch: return start;
    case Anchor::Proportional: return ratio * canvasSize;
  }
  return start;
}
float AxisSize(Anchor anchor, float canvasSize, float start, float end, float ratio,
               float authoredSize) noexcept {
  if (anchor == Anchor::Stretch) return canvasSize - start - end;
  if (anchor == Anchor::Proportional) return ratio * canvasSize;
  return authoredSize;
}
} // namespace

float Snap(float value, float spacing) noexcept {
  if (!std::isfinite(value) || !(spacing > 0.0f)) return value;
  return std::round(value / spacing) * spacing;
}

Rect Resolve(const Section& s, Size canvas) noexcept {
  canvas.width = std::max(1.0f, canvas.width);
  canvas.height = std::max(1.0f, canvas.height);
  Rect r = s.authored;
  r.width = AxisSize(s.horizontal, canvas.width, s.left, s.right, s.widthRatio, s.authored.width);
  r.height = AxisSize(s.vertical, canvas.height, s.top, s.bottom, s.heightRatio, s.authored.height);
  r.width = std::clamp(Positive(r.width, s.minWidth), s.minWidth, std::max(s.minWidth, canvas.width));
  r.height = std::clamp(Positive(r.height, s.minHeight), s.minHeight, std::max(s.minHeight, canvas.height));
  r.x = AxisValue(s.horizontal, canvas.width, s.left, s.right, s.xRatio, r.width);
  r.y = AxisValue(s.vertical, canvas.height, s.top, s.bottom, s.yRatio, r.height);
  if (!s.overrideConstraints) {
    r.x = std::clamp(r.x, 0.0f, std::max(0.0f, canvas.width - r.width));
    r.y = std::clamp(r.y, 0.0f, std::max(0.0f, canvas.height - r.height));
  }
  return r;
}

void CommitRect(Section& s, Rect candidate, Size canvas, float grid) noexcept {
  canvas.width = std::max(1.0f, canvas.width);
  canvas.height = std::max(1.0f, canvas.height);
  if (!std::isfinite(candidate.x)) candidate.x = 0.0f;
  if (!std::isfinite(candidate.y)) candidate.y = 0.0f;
  if (!std::isfinite(candidate.width)) candidate.width = s.minWidth;
  if (!std::isfinite(candidate.height)) candidate.height = s.minHeight;
  if (s.snap && !s.overrideConstraints) {
    candidate.x = Snap(candidate.x, grid);
    candidate.y = Snap(candidate.y, grid);
    candidate.width = Snap(candidate.width, grid);
    candidate.height = Snap(candidate.height, grid);
  }
  candidate.width = std::max(s.minWidth, candidate.width);
  candidate.height = std::max(s.minHeight, candidate.height);
  if (!s.overrideConstraints) {
    candidate.width = std::min(candidate.width, std::max(canvas.width, s.minWidth));
    candidate.height = std::min(candidate.height, std::max(canvas.height, s.minHeight));
    candidate.x = std::clamp(candidate.x, 0.0f, std::max(0.0f, canvas.width - candidate.width));
    candidate.y = std::clamp(candidate.y, 0.0f, std::max(0.0f, canvas.height - candidate.height));
  }
  s.authored = candidate;
  s.left = candidate.x;
  s.right = canvas.width - (candidate.x + candidate.width);
  s.top = candidate.y;
  s.bottom = canvas.height - (candidate.y + candidate.height);
  s.xRatio = candidate.x / canvas.width;
  s.yRatio = candidate.y / canvas.height;
  s.widthRatio = candidate.width / canvas.width;
  s.heightRatio = candidate.height / canvas.height;
}

std::vector<Section> ExampleScene(Size canvas) {
  std::vector<Section> result;
  Section p;
  p.id = 1; p.label = "Numeric parameters"; p.kind = ExampleKind::Parameters;
  p.authored = {16, 16, 260, 186}; p.minWidth = 220; p.minHeight = 150;
  CommitRect(p, p.authored, canvas);
  result.push_back(p);
  Section t;
  t.id = 2; t.label = "Measurements table"; t.kind = ExampleKind::Table;
  t.authored = {296, 16, 350, 186}; t.minWidth = 260; t.minHeight = 150;
  t.horizontal = Anchor::Stretch;
  CommitRect(t, t.authored, canvas);
  result.push_back(t);
  Section plot;
  plot.id = 3; plot.label = "Live plot"; plot.kind = ExampleKind::Plot;
  plot.authored = {16, 222, 630, 260}; plot.minWidth = 300; plot.minHeight = 200;
  plot.horizontal = Anchor::Stretch;
  CommitRect(plot, plot.authored, canvas);
  result.push_back(plot);
  return result;
}
} // namespace uipg
