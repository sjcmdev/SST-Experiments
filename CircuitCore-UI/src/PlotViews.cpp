#include "PlotViews.h"
#include "imgui.h"
#include "implot.h"
#include <algorithm>
#include <cmath>

namespace ccui {
void drawPlots(const Curves& c,const std::vector<Curves>& snapshots,bool logCurrent) {
    using Field=std::vector<double> Curves::*;
    auto plot=[&](const char* title,const char* xLabel,const char* yLabel,Field x,Field y,bool logX=false,bool logY=false,bool equal=false,ImVec2 size=ImVec2(-1,-1)) {
        if (ImPlot::BeginPlot(title,size,equal?ImPlotFlags_Equal:0)) {
            ImPlot::SetupAxes(xLabel,yLabel,ImPlotAxisFlags_AutoFit,ImPlotAxisFlags_AutoFit);
            if (logX) ImPlot::SetupAxisScale(ImAxis_X1,ImPlotScale_Log10);
            if (logY) ImPlot::SetupAxisScale(ImAxis_Y1,ImPlotScale_Log10);
            auto line=[&](const char* name,const Curves& data) {
                const auto& xs=data.*x; const auto& ys=data.*y;
                if (xs.size()!=ys.size()) return;
                if (logCurrent && data.mode==Analysis::DC) {
                    auto values=ys; for (double& v : values) v=std::max(std::abs(v),1e-30);
                    ImPlot::PlotLine(name,xs.data(),values.data(),static_cast<int>(xs.size()));
                } else ImPlot::PlotLine(name,xs.data(),ys.data(),static_cast<int>(xs.size()));
            };
            line("Current",c);
            for (size_t i=0;i<snapshots.size();++i) if (snapshots[i].mode==c.mode) {
                std::string label="Pin "+std::to_string(i+1); line(label.c_str(),snapshots[i]);
            }
            ImPlot::EndPlot();
        }
    };
    if (c.mode==Analysis::DC) { plot("I-V","Source bias [V]",logCurrent?"|I| [A]":"I [A]",&Curves::x,&Curves::current,false,logCurrent); return; }
    if (c.mode==Analysis::CV) { plot("C-V","Bias [V]","C = Im(Y)/omega [F]",&Curves::x,&Curves::capacitance); return; }
    if (ImGui::BeginTabBar("Spectrum views")) {
        if (ImGui::BeginTabItem("Nyquist")) {
            plot("Nyquist (equal aspect)","Z' [ohm]","-Z'' [ohm]",&Curves::realZ,&Curves::minusImagZ,false,false,true);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem("Bode")) {
            float height=std::max(90.f,(ImGui::GetContentRegionAvail().y-8)/2);
            plot("Magnitude","f [Hz]","|Z| [ohm]",&Curves::x,&Curves::magnitude,true,true,false,ImVec2(-1,height));
            plot("Phase","f [Hz]","phase [deg]",&Curves::x,&Curves::phase,true,false,false,ImVec2(-1,height));
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem("Admittance / AS")) {
            float height=std::max(90.f,(ImGui::GetContentRegionAvail().y-8)/2);
            plot("C-f","f [Hz]","Im(Y)/omega [F]",&Curves::x,&Curves::capacitance,true,false,false,ImVec2(-1,height));
            plot("Loss","f [Hz]","G/omega [F]",&Curves::x,&Curves::loss,true,false,false,ImVec2(-1,height));
            ImGui::EndTabItem();
        }
        ImGui::EndTabBar();
    }
}
}
