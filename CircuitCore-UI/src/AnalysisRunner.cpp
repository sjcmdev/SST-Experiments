#include "AnalysisRunner.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <numbers>
#include <stdexcept>

namespace ccui {
using namespace circuitcore;
BuiltDocument compileDocument(const CircuitDocument& d, bool portExcitation) {
    d.validate();
    if (d.elements.empty() || d.ground<0 || d.port[0]<0 || d.port[1]<0)
        throw std::runtime_error("Place elements, ground and both measurement port terminals");
    auto groups=connectedNodes(d);
    auto group=[&](int n) { return groups.at(std::find(d.nodes.begin(),d.nodes.end(),n)-d.nodes.begin()); };
    CircuitBuilder b; std::map<int,NodeId> ids;
    ids[group(d.ground)]=b.ground();
    for (int n : groups) if (!ids.contains(n)) ids[n]=b.addNode("N"+std::to_string(n));
    auto node=[&](int n) { return ids.at(group(n)); };
    BuiltDocument out; out.port={node(d.port[0]),node(d.port[1])};
    if (out.port.positive==out.port.negative) throw std::runtime_error("Measurement port is shorted");
    for (const auto& e : d.elements) {
        NodeId a=node(e.nodes[0]),z=node(e.nodes[1]); DeviceId id;
        switch (e.kind) {
        case Kind::R: id=b.addResistor(a,z,e.name,e.value); break;
        case Kind::C: id=b.addCapacitor(a,z,e.name,e.value); break;
        case Kind::L: id=b.addInductor(a,z,e.name,e.value); break;
        case Kind::CPE: id=b.addConstantPhaseElement(a,z,e.name,e.value,e.secondary); break;
        case Kind::W: id=b.addWarburgElement(a,z,e.name,e.value); break;
        case Kind::PN: id=b.addPnDiode(a,z,e.name); break;
        case Kind::Schottky: id=b.addSchottkyDiode(a,z,e.name); break;
        case Kind::V: id=b.addVoltageSource(a,z,e.name,VoltageSourceDefinition::dc(e.value)); break;
        case Kind::I: id=b.addCurrentSource(a,z,e.name,CurrentSourceDefinition::dc(e.value)); break;
        }
        if (e.kind==Kind::PN || e.kind==Kind::Schottky) {
            b.seedParameter(id,PnDiodeParameters::SaturationCurrent,e.value);
            b.seedParameter(id,PnDiodeParameters::IdealityFactor,e.secondary);
            b.seedParameter(id,PnDiodeParameters::Cj0,e.cj0);
            b.seedParameter(id,PnDiodeParameters::Vbi,e.vbi);
            b.seedParameter(id,PnDiodeParameters::M,e.m);
            b.seedParameter(id,PnDiodeParameters::FC,e.fc);
            b.seedParameter(id,PnDiodeParameters::Tau,e.tau);
        }
        out.devices.push_back(id);
    }
    if (portExcitation) out.portSource=b.addVoltageSource(out.port.positive,out.port.negative,"PortBias",VoltageSourceDefinition::dcAc(0,1));
    out.definition=b.build(); return out;
}
Curves runAnalysis(const CircuitDocument& d, const AnalysisSettings& s) {
    Curves out; out.mode=s.mode;
    try {
        if (static_cast<int>(s.mode)<0 || static_cast<int>(s.mode)>2 || s.sourceElement< -1 ||
            !std::isfinite(s.fmin) || !std::isfinite(s.fmax) || s.fmin<=0 || s.fmax<=s.fmin ||
            s.fmin<1e-12 || s.fmax>1e15 || s.pointsPerDecade<1 || s.pointsPerDecade>100 ||
            !std::isfinite(s.biasMin) || !std::isfinite(s.biasMax) || s.biasMin>=s.biasMax ||
            s.biasPoints<2 || s.biasPoints>301 || !std::isfinite(s.cvFrequency) || s.cvFrequency<=0)
            throw std::runtime_error("Invalid analysis range (f: 1e-12..1e15 Hz, density: 1..100, bias points: 2..301)");
        auto built=compileDocument(d,s.mode!=Analysis::Spectrum && s.sourceElement<0);
        auto registry=DeviceRegistry::createWithBuiltinDevices();
        DiagnosticSink sink;
        auto circuit=Simulator::compile(built.definition,registry,sink);
        out.diagnostics=sink.entries(); if (sink.hasErrors()) return out;
        auto parameters=circuit.defaultParameters();
        auto state=circuit.createInitialState(parameters);
        SimulationEnvironment env;
        auto append=[&](const auto& diagnostics) {
            for (const auto& diagnostic : diagnostics) {
                if (out.diagnostics.size()>=50) break;
                if (std::none_of(out.diagnostics.begin(),out.diagnostics.end(),[&](const auto& x) { return x.code==diagnostic.code && x.message==diagnostic.message; }))
                    out.diagnostics.push_back(diagnostic);
            }
        };
        constexpr double tau=2*std::numbers::pi;
        const double nan=std::numeric_limits<double>::quiet_NaN();
        if (s.mode==Analysis::Spectrum) {
            ImpedanceSweepOptions options; options.port=built.port;
            int count=static_cast<int>(std::ceil(std::log10(s.fmax/s.fmin)*s.pointsPerDecade))+1;
            if (count>1201) throw std::runtime_error("Maximum 1201 frequency points");
            for (int i=0;i<count;++i) options.frequenciesHz.push_back(s.fmin*std::pow(s.fmax/s.fmin,double(i)/(count-1)));
            auto result=Simulator::impedanceSweep(circuit,parameters,env,state,options); append(result.diagnostics);
            for (const auto& p : result.points) {
                bool ok=isUsableResult(p.status) && std::isfinite(p.impedance.real()) && std::isfinite(p.impedance.imag()) &&
                    std::isfinite(p.admittance.real()) && std::isfinite(p.admittance.imag());
                if (!ok) { SimulationDiagnostic diagnostic; diagnostic.severity=DiagnosticSeverity::Error;
                    diagnostic.message="Unusable impedance point at "+std::to_string(p.frequencyHz)+" Hz (check ideal sources across the port)"; append(std::vector{diagnostic}); }
                out.x.push_back(p.frequencyHz); out.realZ.push_back(ok?p.impedance.real():nan);
                out.minusImagZ.push_back(ok?-p.impedance.imag():nan); out.magnitude.push_back(ok?std::abs(p.impedance):nan);
                out.phase.push_back(ok?std::arg(p.impedance)*360/tau:nan);
                out.capacitance.push_back(ok?p.admittance.imag()/(tau*p.frequencyHz):nan);
                out.loss.push_back(ok?p.admittance.real()/(tau*p.frequencyHz):nan);
            }
        } else {
            // A virtual port source is analysis-only; it never changes the saved schematic.
            DeviceId source;
            if (s.sourceElement>=0) {
                const auto& e=d.elements.at(s.sourceElement);
                if (e.kind!=Kind::V) throw std::runtime_error("Bias source must be a voltage source");
                source=built.devices.at(s.sourceElement);
                if (s.mode==Analysis::CV) {
                    const auto& terminals=circuit.devices().at(source.value()).terminals;
                    if (terminals[0]!=built.port.positive || terminals[1]!=built.port.negative)
                        throw std::runtime_error("C-V source must connect P+ to P- in that order");
                }
            } else {
                source=built.portSource;
            }
            parameters.set(source,SourceParameters::AcMagnitude,1.0);
            if (s.mode==Analysis::DC) {
                DcSweepOptions options; options.source=source; options.start=s.biasMin; options.stop=s.biasMax;
                options.step=(s.biasMax-s.biasMin)/(s.biasPoints-1); options.observations.observeDeviceCurrent(source);
                auto result=Simulator::dcSweep(circuit,parameters,env,state,options); append(result.diagnostics);
                for (const auto& p : result.points) { out.x.push_back(p.sourceValue);
                    out.current.push_back(isUsableResult(p.status) && !p.deviceCurrents.empty()?-p.deviceCurrents[0]:nan); }
            } else {
                // Every acSweep performs a fresh DC solve at this bias before linearizing.
                AcSweepOptions options; options.frequenciesHz={s.cvFrequency}; options.observations.observeDeviceCurrent(source);
                for (int i=0;i<s.biasPoints;++i) {
                    double bias=s.biasMin+(s.biasMax-s.biasMin)*i/(s.biasPoints-1);
                    parameters.set(source,SourceParameters::DcValue,bias);
                    auto result=Simulator::acSweep(circuit,parameters,env,state,options); append(result.diagnostics);
                    double c=nan;
                    if (!result.points.empty() && isUsableResult(result.points[0].status) && !result.points[0].deviceCurrents.empty()) {
                        c=-result.points[0].deviceCurrents[0].imag()/(tau*s.cvFrequency);
                        state=result.linearizationPoint.finalState;
                    }
                    out.x.push_back(bias); out.capacitance.push_back(c);
                }
            }
        }
    } catch (const std::exception& e) {
        SimulationDiagnostic diagnostic; diagnostic.severity=DiagnosticSeverity::Error; diagnostic.message=e.what();
        out.diagnostics.push_back(diagnostic);
    }
    return out;
}
void exportCsv(const Curves& c, const std::string& path) {
    std::ofstream out(path); out.exceptions(std::ios::failbit|std::ios::badbit); out << std::setprecision(17);
    if (c.mode==Analysis::Spectrum) {
        out << "f_Hz,ReZ_ohm,minus_ImZ_ohm,absZ_ohm,phase_deg,C_F,G_over_omega_F\n";
        for (size_t i=0;i<c.x.size();++i) out << c.x[i] << ',' << c.realZ[i] << ',' << c.minusImagZ[i] << ',' << c.magnitude[i] << ',' << c.phase[i] << ',' << c.capacitance[i] << ',' << c.loss[i] << '\n';
    } else {
        out << (c.mode==Analysis::DC?"bias_V,current_A\n":"bias_V,C_F\n");
        for (size_t i=0;i<c.x.size();++i) out << c.x[i] << ',' << (c.mode==Analysis::DC?c.current[i]:c.capacitance[i]) << '\n';
    }
    out.close();
}
int selfCheck() {
    try {
        auto require=[](bool ok,const char* message) { if (!ok) throw std::runtime_error(message); };
        auto d=importString("R0-p(R1,C1)"); d.elements[0].value=20; d.elements[1].value=500; d.elements[2].value=20e-6;
        auto built=compileDocument(d); require(built.definition.devices().size()==3,"compile device count");
        AnalysisSettings s; s.fmin=1e-6; s.fmax=1e9; s.pointsPerDecade=2;
        auto result=runAnalysis(d,s);
        require(result.x.size()==31,"Randles sweep count");
        require(std::abs(result.realZ.front()-520)<1e-5,"Randles low-frequency limit");
        require(std::abs(result.realZ.back()-20)<1e-5,"Randles high-frequency limit");
        auto text=exportString(d); auto roundtrip=importString(text);
        require(roundtrip.elements.size()==3,"series/parallel export roundtrip");
        require(importString("R0-p(R1,CPE1)-W1").elements.size()==4,"CPE/Warburg parser");
        require(importString("p(R0-C0,R1-C1)").elements.size()==4,"nested series branches");
        for (const auto& bad : {"", "R0-", "p(R0)", "R0-R0", "R0junk", "p(R0,C0", "Q0"}) {
            bool rejected=false; try { importString(bad); } catch (...) { rejected=true; }
            require(rejected,"malformed string accepted");
        }
        auto path=(std::filesystem::temp_directory_path()/("ccui-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count())+".json")).string();
        d.save(path); d.save(path); auto loaded=CircuitDocument::load(path);
        require(CircuitDocument::load(path+".bak").elements[1].value==500,"previous JSON retained on replace");
        std::filesystem::remove(path); std::filesystem::remove(path+".bak");
        require(loaded.elements[1].value==500 && loaded.wires.size()==d.wires.size(),"JSON roundtrip");
        s.mode=Analysis::DC; result=runAnalysis(d,s);
        require(!result.current.empty() && std::abs(result.current.front()-s.biasMin/520)<1e-8,"DC port excitation");
        s.mode=Analysis::CV; result=runAnalysis(d,s);
        require(result.capacitance.size()==81 && std::isfinite(result.capacitance.front()),"biased AC C-V");
        auto parallel=importString("p(R0,C0)"); s.cvFrequency=1234;
        result=runAnalysis(parallel,s);
        require(result.capacitance.size()==81 && std::abs(result.capacitance[40]-1e-6)<1e-15,"C-V capacitance value");
        int vi=parallel.add(Kind::V,{40,300}); auto terminals=parallel.elements[vi].nodes;
        parallel.wires.push_back({terminals[0],parallel.port[0]}); parallel.wires.push_back({terminals[1],parallel.port[1]});
        s.sourceElement=vi; result=runAnalysis(parallel,s);
        require(result.capacitance.size()==81 && std::abs(result.capacitance[40]-1e-6)<1e-15,"explicit C-V bias source");
        for (auto kind : {Kind::PN,Kind::Schottky}) {
            CircuitDocument diode;
            diode.add(kind,{});
            auto& e=diode.elements[0]; e.cj0=2e-9; e.vbi=.8; e.m=.5; e.fc=.4; e.tau=1e-8;
            diode.ground=e.nodes[1]; diode.port=e.nodes;
            diode.save(path); auto saved=CircuitDocument::load(path);
            require(saved.elements[0].cj0==e.cj0 && saved.elements[0].vbi==e.vbi &&
                    saved.elements[0].m==e.m && saved.elements[0].fc==e.fc && saved.elements[0].tau==e.tau,"diode JSON parameters");
            std::filesystem::remove(path);
            AnalysisSettings cv; cv.mode=Analysis::CV; cv.biasMin=-2; cv.biasMax=-.1; cv.biasPoints=5;
            auto curve=runAnalysis(saved,cv);
            require(curve.capacitance.size()==5,"diode C-V points");
            for (size_t i=0;i<curve.x.size();++i)
                require(std::abs(curve.capacitance[i]-e.cj0/std::sqrt(1-curve.x[i]/e.vbi))<1e-16,"diode C-V analytic");
        }
        s=AnalysisSettings{};
        for (const auto& text : {"R0-p(R1-W1,C1)","R0-p(R1,C1)-p(R2,C2)","R0-p(S1,C1)","R0-p(R1,CPE1)","R0-p(R1,C1)-W1","R0-C1","R0-CPE1"}) {
            auto curves=runAnalysis(importString(text),s);
            require(!curves.x.empty() && std::all_of(curves.realZ.begin(),curves.realZ.end(),[](double x) { return std::isfinite(x); }),"example/CPE spectrum");
        }
        auto invalid=importString("R0"); invalid.elements[0].value=-1;
        auto rejected=runAnalysis(invalid,s);
        require(rejected.x.empty() && !rejected.diagnostics.empty(),"invalid parameter diagnostic");
        // Exported topology must retain the same two-terminal impedance, including nested branches.
        auto nested=importString("p(R0-p(R1,C1),R2-p(R3,C3))");
        auto exported=importString(exportString(nested));
        auto before=runAnalysis(nested,s),after=runAnalysis(exported,s);
        require(before.x.size()==after.x.size() && !before.x.empty(),"nested export point count");
        for (size_t i=0;i<before.x.size();++i) require(std::abs(before.realZ[i]-after.realZ[i])<1e-8 && std::abs(before.minusImagZ[i]-after.minusImagZ[i])<1e-8,"nested export impedance");
        exportCsv(before,path+".csv");
        { std::ifstream csv(path+".csv"); std::string line; size_t rows=0;
            std::getline(csv,line); require(line=="f_Hz,ReZ_ohm,minus_ImZ_ohm,absZ_ohm,phase_deg,C_F,G_over_omega_F","CSV header");
            while (std::getline(csv,line)) { require(std::count(line.begin(),line.end(),',')==6,"CSV columns"); ++rows; }
            require(rows==before.x.size(),"CSV row count"); }
        std::filesystem::remove(path+".csv");
        d.wires.push_back({d.port[0],d.port[1]});
        result=runAnalysis(d,s); require(!result.diagnostics.empty() && result.x.empty(),"shorted port rejected");
        std::cout << "CircuitCore-UI self-check PASS: parser, compile, Randles limits, JSON, DC, C-V, diagnostics\n";
        return 0;
    } catch (const std::exception& e) { std::cerr << "Self-check FAIL: " << e.what() << '\n'; return 1; }
}
}
