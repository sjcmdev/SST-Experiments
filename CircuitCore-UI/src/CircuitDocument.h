#pragma once
#include <array>
#include <string>
#include <vector>

namespace ccui {
enum class Kind { R, C, L, CPE, W, PN, Schottky, V, I };
const char* typeName(Kind kind);
const char* unit(Kind kind);
struct Point { float x = 0, y = 0; };
struct Element {
    Kind kind = Kind::R;
    std::string name;
    std::array<int, 2> nodes{};
    Point position;
    int rotation = 0;
    double value = 100, secondary = 1;
    double cj0 = 0, vbi = .7, m = .5, fc = .5, tau = 0;
};
struct Wire { int a, b; };
struct CircuitDocument {
    std::vector<int> nodes;
    std::vector<Element> elements;
    std::vector<Wire> wires;
    int ground = -1;
    std::array<int, 2> port{-1, -1};
    int add(Kind kind, Point position, std::string name = {});
    void erase(int index);
    Point terminal(int node) const;
    void validate() const;
    void save(const std::string& path) const;
    static CircuitDocument load(const std::string& path);
};
CircuitDocument importString(const std::string& text);
std::string exportString(const CircuitDocument& document);
// Wire equivalence classes, indexed by document.nodes order.
std::vector<int> connectedNodes(const CircuitDocument& document);
}
