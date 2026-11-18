#pragma once
#include "CircuitDocument.h"
#include "CircuitCore/CircuitCore.h"

namespace ccui {
struct BuiltDocument {
    circuitcore::CircuitDefinition definition;
    circuitcore::MeasurementPort port;
    std::vector<circuitcore::DeviceId> devices;
    circuitcore::DeviceId portSource;
};
BuiltDocument compileDocument(const CircuitDocument& document, bool portExcitation = false);
enum class Analysis { Spectrum, DC, CV };
struct AnalysisSettings {
    Analysis mode = Analysis::Spectrum;
    double fmin = 1, fmax = 1e6;
    int pointsPerDecade = 20;
    double biasMin = -1, biasMax = .6, cvFrequency = 1000;
    int biasPoints = 81;
    int sourceElement = -1;
};
struct Curves {
    Analysis mode = Analysis::Spectrum;
    std::vector<double> x, realZ, minusImagZ, magnitude, phase, capacitance, loss, current;
    std::vector<circuitcore::SimulationDiagnostic> diagnostics;
};
Curves runAnalysis(const CircuitDocument& document, const AnalysisSettings& settings);
void exportCsv(const Curves& curves, const std::string& path);
int selfCheck();
}
