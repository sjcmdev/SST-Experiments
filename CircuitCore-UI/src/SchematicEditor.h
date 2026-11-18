#pragma once
#include "CircuitDocument.h"
#include "imgui.h"
namespace ccui {
class SchematicEditor {
public:
    bool draw(CircuitDocument& document);
    bool properties(CircuitDocument& document);
    void reset() { selected=-1; terminal=-1; pending=-1; }
private:
    enum class Tool { Select, Wire, Ground, Positive, Negative };
    Tool tool=Tool::Select;
    int selected=-1, terminal=-1, pending=-1, palette=-1;
    float zoom=1;
    ImVec2 pan{20,20}, moveMouse{};
    Point moveStart{};
};
}
