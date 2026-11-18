#include "LayoutModel.hpp"
#include <cmath>
#include <iostream>
#include <stdexcept>

using namespace uipg;
static void expect(bool yes, const char* detail) {
  if (!yes) throw std::runtime_error(detail);
}
static bool eq(float a, float b) { return std::abs(a-b) < 0.001f; }

int main() {
  const Size canvas{800, 600};
  Section start;
  start.snap = false;
  CommitRect(start, {100, 50, 200, 100}, canvas);
  auto r = Resolve(start, canvas);
  expect(eq(r.x,100) && eq(r.y,50) && eq(r.width,200), "start-anchor roundtrip");

  start.horizontal = Anchor::End;
  r = Resolve(start, {1000,600});
  expect(eq(r.x, 300) && eq(r.width, 200), "right anchor responsive position");

  start.horizontal = Anchor::Stretch;
  r = Resolve(start, {1000,600});
  expect(eq(r.x,100) && eq(r.width,400), "stretch width preserves margins");

  start.horizontal = Anchor::Proportional;
  r = Resolve(start, {1600,600});
  expect(eq(r.x,200) && eq(r.width,400), "proportional scaling");

  Section snap;
  CommitRect(snap, {13, 18, 167, 105}, canvas);
  r = Resolve(snap, canvas);
  expect(eq(r.x,16) && eq(r.y,16) && eq(r.width,168), "snap-to-grid");

  Section constrained;
  CommitRect(constrained, {-150, -150, 900, 700}, canvas);
  r = Resolve(constrained, canvas);
  expect(eq(r.x,0) && eq(r.y,0) && eq(r.width,800) && eq(r.height,600), "canvas constraints");

  Section manual;
  manual.overrideConstraints = true;
  CommitRect(manual, {-30, -40, 245, 130}, canvas);
  r = Resolve(manual, canvas);
  expect(eq(r.x,-30) && eq(r.y,-40) && eq(r.width,245), "manual override preserves coordinates");

  const auto examples = ExampleScene(canvas);
  expect(examples.size()==3 && examples[0].id!=examples[1].id, "initial example scene");
  expect(Resolve(examples[1], {1000,600}).width > Resolve(examples[1],canvas).width,
         "example table stretches on canvas resize");

  std::cout << "All 8 layout tests passed.\n";
  return 0;
}
