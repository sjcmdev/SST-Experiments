#pragma once
#include <algorithm>
#include <cmath>
#include <string>
#include <vector>

namespace uipg {
struct Size { float width{800.0f}; float height{600.0f}; };
struct Rect { float x{0.0f}, y{0.0f}, width{200.0f}, height{150.0f}; };
enum class Anchor { Start, End, Stretch, Proportional };
enum class ExampleKind { Parameters, Table, Plot, Buttons };

struct Section {
  int id{0};
  std::string label{"Section"};
  ExampleKind kind{ExampleKind::Parameters};
  Rect authored{};
  Anchor horizontal{Anchor::Start};
  Anchor vertical{Anchor::Start};
  float left{0.0f}, right{0.0f}, top{0.0f}, bottom{0.0f};
  float xRatio{0.0f}, yRatio{0.0f}, widthRatio{0.25f}, heightRatio{0.25f};
  float minWidth{100.0f}, minHeight{70.0f};
  bool snap{true};
  bool overrideConstraints{false};
  bool visible{true};
  bool locked{false};
};

float Snap(float value, float spacing) noexcept;
Rect Resolve(const Section& section, Size canvas) noexcept;
void CommitRect(Section& section, Rect candidate, Size canvas, float grid = 8.0f) noexcept;
std::vector<Section> ExampleScene(Size canvas);
} // namespace uipg
