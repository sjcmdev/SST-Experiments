#pragma once
#include "AnalysisRunner.h"
#include "SchematicEditor.h"
namespace ccui {
class App {
public:
    App();
    void draw();
private:
    CircuitDocument document;
    SchematicEditor editor;
    AnalysisSettings settings;
    Curves curves;
    std::vector<Curves> snapshots;
    bool dirty=true, logCurrent=false;
    double changedAt=-1;
    char circuitText[4096]="R0-p(R1,C1)";
    char documentPath[512]="circuit.json", csvPath[512]="curves.csv";
    std::string message;
    void example(int index);
};
}
