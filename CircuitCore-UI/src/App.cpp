#include "App.h"
#include "PlotViews.h"
#include <cstdio>
#include <exception>

namespace ccui {
App::App() { example(0); }
void App::example(int index) {
    static const char* strings[]{"R0-p(R1,C1)","R0-p(R1,C1,W1)","R0-p(R1,C1)-p(R2,C2)","R0-p(S1,C1)"};
    document=importString(strings[index]);
    for (auto& e : document.elements) {
        if (e.kind==Kind::R) e.value=e.name=="R0"?20:(e.name=="R1"?500:200);
        if (e.kind==Kind::C) e.value=index==3?1e-9:(e.name=="C1"?20e-6:1e-6);
    }
    std::snprintf(circuitText,sizeof(circuitText),"%s",strings[index]);
    editor.reset(); settings.sourceElement=-1; dirty=true; changedAt=-1;
}
void App::draw() {
    const auto* viewport=ImGui::GetMainViewport();
    ImGui::SetNextWindowPos(viewport->WorkPos); ImGui::SetNextWindowSize(viewport->WorkSize);
    ImGui::Begin("CircuitCore-UI",nullptr,ImGuiWindowFlags_NoDecoration|ImGuiWindowFlags_NoMove|ImGuiWindowFlags_NoSavedSettings);
    bool changed=false;
    ImGui::BeginChild("Controls",ImVec2(300,0),ImGuiChildFlags_Borders);
    ImGui::SeparatorText("CircuitCore-UI");
    if (ImGui::BeginCombo("Examples","Choose...")) {
        const char* names[]{"Randles","Randles + parallel Warburg","R-(RC)(RC), two arcs","Schottky + Cj + Rs"};
        for (int i=0;i<4;++i) if (ImGui::Selectable(names[i])) { example(i); changed=true; }
        ImGui::EndCombo();
    }
    ImGui::InputTextMultiline("##circuit string",circuitText,sizeof(circuitText),ImVec2(-1,50));
    if (ImGui::Button("Import string")) {
        try { auto imported=importString(circuitText); document=std::move(imported); editor.reset(); settings.sourceElement=-1; changed=true; message="Imported (default parameter values)"; }
        catch (const std::exception& e) { message=e.what(); }
    }
    ImGui::SameLine();
    if (ImGui::Button("Export string")) {
        try { auto text=exportString(document); std::snprintf(circuitText,sizeof(circuitText),"%s",text.c_str()); message="String exported (topology only)"; }
        catch (const std::exception& e) { message=e.what(); }
    }
    ImGui::InputText("JSON path",documentPath,sizeof(documentPath));
    if (ImGui::Button("Save JSON")) {
        try { document.save(documentPath); message="Saved JSON"; } catch (const std::exception& e) { message=e.what(); }
    }
    ImGui::SameLine();
    if (ImGui::Button("Load JSON")) {
        try { auto loaded=CircuitDocument::load(documentPath); document=std::move(loaded); editor.reset(); settings.sourceElement=-1; changed=true; message="Loaded JSON"; }
        catch (const std::exception& e) { message=e.what(); }
    }
    changed|=editor.properties(document);
    ImGui::SeparatorText("Analysis");
    int mode=static_cast<int>(settings.mode);
    changed|=ImGui::RadioButton("Z / Y",&mode,0); ImGui::SameLine();
    changed|=ImGui::RadioButton("I-V",&mode,1); ImGui::SameLine();
    changed|=ImGui::RadioButton("C-V",&mode,2); settings.mode=static_cast<Analysis>(mode);
    if (settings.mode==Analysis::Spectrum) {
        changed|=ImGui::InputDouble("f min [Hz]",&settings.fmin,0,0,"%.6g");
        changed|=ImGui::InputDouble("f max [Hz]",&settings.fmax,0,0,"%.6g");
        changed|=ImGui::InputInt("points/dec",&settings.pointsPerDecade);
    } else {
        changed|=ImGui::InputDouble("Bias min [V]",&settings.biasMin);
        changed|=ImGui::InputDouble("Bias max [V]",&settings.biasMax);
        changed|=ImGui::InputInt("Bias points",&settings.biasPoints);
        if (settings.sourceElement>=static_cast<int>(document.elements.size()) ||
            (settings.sourceElement>=0 && document.elements[settings.sourceElement].kind!=Kind::V)) { settings.sourceElement=-1; changed=true; }
        const char* source=settings.sourceElement<0?"Virtual source at port":document.elements[settings.sourceElement].name.c_str();
        if (ImGui::BeginCombo("Bias source",source)) {
            if (ImGui::Selectable("Virtual source at port",settings.sourceElement<0)) { settings.sourceElement=-1; changed=true; }
            for (size_t i=0;i<document.elements.size();++i) if (document.elements[i].kind==Kind::V && ImGui::Selectable(document.elements[i].name.c_str(),settings.sourceElement==static_cast<int>(i))) { settings.sourceElement=static_cast<int>(i); changed=true; }
            ImGui::EndCombo();
        }
        if (settings.mode==Analysis::CV) changed|=ImGui::InputDouble("AC f [Hz]",&settings.cvFrequency,0,0,"%.6g");
        else ImGui::Checkbox("Log |I|",&logCurrent);
    }
    ImGui::TextDisabled("Live update: 180 ms debounce");
    if (dirty || changed) ImGui::TextUnformatted("Pending recompute...");
    ImGui::BeginDisabled(dirty || changed || curves.x.empty());
    if (ImGui::Button("Pin curves") && snapshots.size()<8) snapshots.push_back(curves);
    ImGui::SameLine(); ImGui::Text("%zu / 8",snapshots.size());
    ImGui::InputText("CSV path",csvPath,sizeof(csvPath));
    if (ImGui::Button("Export current CSV")) {
        try { exportCsv(curves,csvPath); message="Exported current curves"; } catch (const std::exception& e) { message=e.what(); }
    }
    ImGui::EndDisabled();
    if (ImGui::Button("Clear pins")) snapshots.clear();
    if (!message.empty()) ImGui::TextWrapped("%s",message.c_str());
    ImGui::SeparatorText("Diagnostics");
    if (curves.diagnostics.empty()) ImGui::TextUnformatted("No diagnostics");
    for (const auto& diagnostic : curves.diagnostics) {
        auto color=diagnostic.severity==circuitcore::DiagnosticSeverity::Error?ImVec4(1,.4f,.3f,1):ImVec4(1,.8f,.3f,1);
        ImGui::PushStyleColor(ImGuiCol_Text,color); ImGui::TextWrapped("[%d] %s",static_cast<int>(diagnostic.code),diagnostic.message.c_str()); ImGui::PopStyleColor();
    }
    ImGui::EndChild(); ImGui::SameLine();
    ImGui::BeginChild("Workspace",ImVec2(0,0));
    float canvasHeight=ImGui::GetContentRegionAvail().y*.49f;
    ImGui::BeginChild("Schematic",ImVec2(0,canvasHeight),ImGuiChildFlags_Borders);
    changed|=editor.draw(document); ImGui::EndChild();
    if (changed) { dirty=true; changedAt=ImGui::GetTime(); }
    // shortcut: synchronous solves suit small circuits; use a worker before embedding larger sweeps.
    if (dirty && ImGui::GetTime()-changedAt>=.18) { curves=runAnalysis(document,settings); dirty=false; }
    ImGui::BeginChild("Plots",ImVec2(0,0),ImGuiChildFlags_Borders);
    drawPlots(curves,snapshots,logCurrent); ImGui::EndChild();
    ImGui::EndChild(); ImGui::End();
}
}
