#include "SchematicEditor.h"
#include <algorithm>
#include <cmath>
#include <cstdio>

namespace ccui {
namespace {
float snap(float x) { return std::round(x/20)*20; }
bool logValue(const char* label,double& value,double minimum,double maximum) {
    return ImGui::DragScalar(label,ImGuiDataType_Double,&value,0.02f,&minimum,&maximum,"%.6g",ImGuiSliderFlags_Logarithmic|ImGuiSliderFlags_AlwaysClamp);
}
}
bool SchematicEditor::properties(CircuitDocument& d) {
    bool changed=false;
    if (selected<0 || selected>=static_cast<int>(d.elements.size())) { ImGui::TextWrapped("Select an element to edit its parameters."); return false; }
    auto& e=d.elements[selected];
    ImGui::SeparatorText("Selected element"); ImGui::Text("%s (%s)",e.name.c_str(),typeName(e.kind));
    ImGui::Text("Value [%s]",unit(e.kind));
    if (e.kind==Kind::V || e.kind==Kind::I) {
        changed|=logValue("DC value",e.value,-1e9,1e9);
    } else changed|=logValue("Value",e.value,1e-18,1e12);
    if (e.kind==Kind::CPE) changed|=logValue("Exponent n",e.secondary,.001,1);
    if (e.kind==Kind::PN || e.kind==Kind::Schottky) {
        changed|=logValue("Ideality n",e.secondary,.1,10);
        changed|=logValue("Cj0 [F]",e.cj0,0,1);
        changed|=logValue("Vbi [V]",e.vbi,1e-6,1e3);
        changed|=logValue("Grading m",e.m,0,1);
        changed|=logValue("FC",e.fc,0,.999);
        changed|=logValue("tau [s]",e.tau,0,1);
    }
    if (ImGui::Button("Rotate 90 (R)")) { e.rotation=(e.rotation+1)%4; changed=true; }
    ImGui::SameLine();
    if (ImGui::Button("Delete")) { d.erase(selected); reset(); return true; }
    if (terminal>=0) {
        ImGui::Text("Terminal N%d",terminal);
        if (ImGui::Button("Remove wires at terminal")) { std::erase_if(d.wires,[&](auto w) { return w.a==terminal || w.b==terminal; }); changed=true; }
    }
    return changed;
}
bool SchematicEditor::draw(CircuitDocument& d) {
    bool changed=false;
    for (int k=0;k<=8;++k) {
        if (k) ImGui::SameLine();
        if (ImGui::Selectable(typeName(static_cast<Kind>(k)),palette==k,0,ImVec2(k==3?40.f:24.f,20))) { palette=k; tool=Tool::Select; pending=-1; }
    }
    const char* tools[]{"Select","Wire","Ground","Port +","Port -"};
    for (int i=0;i<5;++i) {
        if (i) ImGui::SameLine();
        if (ImGui::Selectable(tools[i],palette<0 && static_cast<int>(tool)==i,0,ImVec2(65,20))) { tool=static_cast<Tool>(i); palette=-1; pending=-1; }
    }
    ImGui::TextDisabled("Click terminals to connect / assign. Wheel: zoom, middle/right drag: pan. Esc: cancel.");
    auto origin=ImGui::GetCursorScreenPos(); auto size=ImGui::GetContentRegionAvail();
    size.x=std::max(50.f,size.x); size.y=std::max(50.f,size.y);
    ImGui::InvisibleButton("schematic",size,ImGuiButtonFlags_MouseButtonLeft|ImGuiButtonFlags_MouseButtonMiddle|ImGuiButtonFlags_MouseButtonRight);
    bool hovered=ImGui::IsItemHovered(); auto& io=ImGui::GetIO();
    auto local=[&](ImVec2 p) -> Point { return {(p.x-origin.x-pan.x)/zoom,(p.y-origin.y-pan.y)/zoom}; };
    auto screen=[&](Point p) -> ImVec2 { return {origin.x+pan.x+p.x*zoom,origin.y+pan.y+p.y*zoom}; };
    if (hovered && io.MouseWheel!=0) {
        auto before=local(io.MousePos); zoom=std::clamp(zoom*std::pow(1.15f,io.MouseWheel),.3f,3.f);
        pan={io.MousePos.x-origin.x-before.x*zoom,io.MousePos.y-origin.y-before.y*zoom};
    }
    if (hovered && (ImGui::IsMouseDragging(ImGuiMouseButton_Middle,0) || ImGui::IsMouseDragging(ImGuiMouseButton_Right,0))) {
        pan.x+=io.MouseDelta.x; pan.y+=io.MouseDelta.y;
    }
    if (ImGui::IsKeyPressed(ImGuiKey_Escape)) { palette=-1; pending=-1; tool=Tool::Select; }
    int hitNode=-1,hitElement=-1; Point mouse=local(io.MousePos);
    for (size_t i=0;i<d.elements.size();++i) {
        const auto& e=d.elements[i]; float dx=mouse.x-e.position.x,dy=mouse.y-e.position.y;
        if (std::abs(dx)<(e.rotation%2?24:42) && std::abs(dy)<(e.rotation%2?42:24)) hitElement=static_cast<int>(i);
        for (int n : e.nodes) { auto p=d.terminal(n); if (std::hypot(p.x-mouse.x,p.y-mouse.y)<10/zoom) { hitNode=n; hitElement=static_cast<int>(i); } }
    }
    if (hovered && ImGui::IsMouseClicked(ImGuiMouseButton_Left)) {
        if (palette>=0) {
            if (d.elements.size()<128) { selected=d.add(static_cast<Kind>(palette),{snap(mouse.x),snap(mouse.y)}); terminal=-1; moveStart=d.elements[selected].position; moveMouse=io.MousePos; changed=true; }
            palette=-1;
        } else if (hitNode>=0 && tool!=Tool::Select) {
            switch (tool) {
            case Tool::Wire:
                if (pending<0) pending=hitNode;
                else { if (pending!=hitNode) { d.wires.push_back({pending,hitNode}); changed=true; } pending=-1; }
                break;
            case Tool::Ground: d.ground=hitNode; changed=true; break;
            case Tool::Positive: d.port[0]=hitNode; changed=true; break;
            case Tool::Negative: d.port[1]=hitNode; changed=true; break;
            default: break;
            }
        } else {
            selected=hitElement; terminal=hitNode;
            if (selected>=0) { moveStart=d.elements[selected].position; moveMouse=io.MousePos; }
        }
    }
    if (tool==Tool::Select && palette<0 && selected>=0 && terminal<0 && ImGui::IsItemActive() && ImGui::IsMouseDragging(ImGuiMouseButton_Left)) {
        auto& p=d.elements[selected].position;
        Point next{snap(moveStart.x+(io.MousePos.x-moveMouse.x)/zoom),snap(moveStart.y+(io.MousePos.y-moveMouse.y)/zoom)};
        if (p.x!=next.x || p.y!=next.y) { p=next; changed=true; }
    }
    if (hovered && selected>=0 && !io.WantTextInput) {
        if (ImGui::IsKeyPressed(ImGuiKey_R)) { auto& r=d.elements[selected].rotation; r=(r+1)%4; changed=true; }
        if (ImGui::IsKeyPressed(ImGuiKey_Delete)) { d.erase(selected); reset(); changed=true; }
    }
    auto* draw=ImGui::GetWindowDrawList(); draw->PushClipRect(origin,{origin.x+size.x,origin.y+size.y},true);
    draw->AddRectFilled(origin,{origin.x+size.x,origin.y+size.y},IM_COL32(20,25,33,255));
    float step=20*zoom;
    for (float x=std::fmod(pan.x,step);x<size.x;x+=step) for (float y=std::fmod(pan.y,step);y<size.y;y+=step)
        draw->AddCircleFilled({origin.x+x,origin.y+y},1,IM_COL32(52,60,72,255));
    for (auto w : d.wires) {
        auto a=screen(d.terminal(w.a)),b=screen(d.terminal(w.b)); float middle=(a.x+b.x)/2;
        ImVec2 points[]{a,{middle,a.y},{middle,b.y},b}; draw->AddPolyline(points,4,IM_COL32(100,180,220,255),0,2);
    }
    for (size_t i=0;i<d.elements.size();++i) {
        const auto& e=d.elements[i]; auto color=selected==static_cast<int>(i)?IM_COL32(255,205,90,255):IM_COL32(215,227,235,255);
        auto at=[&](float x,float y) { Point p{x,y}; for (int r=0;r<e.rotation;++r) p={-p.y,p.x}; return screen({e.position.x+p.x,e.position.y+p.y}); };
        auto line=[&](float x,float y,float a,float b) { draw->AddLine(at(x,y),at(a,b),color,2); };
        line(-40,0,-18,0); line(18,0,40,0);
        switch (e.kind) {
        case Kind::R:
            line(-18,-9,18,-9); line(18,-9,18,9); line(18,9,-18,9); line(-18,9,-18,-9); break;
        case Kind::C: case Kind::CPE:
            line(-18,0,-5,0); line(5,0,18,0);
            line(-5,-16,e.kind==Kind::CPE?-11.f:-5.f,16); line(5,-16,e.kind==Kind::CPE?11.f:5.f,16); break;
        case Kind::L:
            for (int coil=0;coil<4;++coil) { float center=-13.5f+9*coil;
                ImVec2 previous=at(center-4.5f,0);
                for (int a=1;a<=12;++a) { float angle=3.14159265f*a/12; auto next=at(center-4.5f*std::cos(angle),-9*std::sin(angle)); draw->AddLine(previous,next,color,2); previous=next; }
            } break;
        case Kind::W:
            for (int j=0;j<3;++j) { float x=-18.f+j*12; line(x,-10,x+6,10); line(x+6,10,x+12,-10); } break;
        case Kind::PN: case Kind::Schottky:
            line(-18,-13,-18,13); line(-18,-13,14,0); line(-18,13,14,0); line(14,-15,14,15); line(14,0,18,0);
            if (e.kind==Kind::Schottky) { line(14,-15,20,-15); line(14,15,8,15); } break;
        case Kind::V: case Kind::I:
            draw->AddCircle(at(0,0),18*zoom,color,32,2);
            if (e.kind==Kind::V) { line(-10,-5,-10,5); line(-15,0,-5,0); line(6,0,14,0); }
            else { line(12,0,-12,0); line(-12,0,-5,-6); line(-12,0,-5,6); } break;
        }
        auto label=screen({e.position.x-30,e.position.y-34}); draw->AddText(label,color,e.name.c_str());
        char value[64]; std::snprintf(value,sizeof(value),"%.3g %s",e.value,unit(e.kind));
        draw->AddText(screen({e.position.x-30,e.position.y+24}),IM_COL32(135,155,175,255),value);
        for (int n : e.nodes) {
            auto p=screen(d.terminal(n)); draw->AddCircleFilled(p,4,hitNode==n?IM_COL32(255,220,110,255):IM_COL32(110,195,235,255));
            if (d.ground==n) { draw->AddLine(p,{p.x,p.y+15},color,2); for (int j=0;j<3;++j) draw->AddLine({p.x-10.f+3*j,p.y+15.f+4*j},{p.x+10.f-3*j,p.y+15.f+4*j},color,2); }
            for (int port=0;port<2;++port) if (d.port[port]==n) { auto pc=port?IM_COL32(250,150,100,255):IM_COL32(100,240,170,255);
                draw->AddCircle(p,8,pc,20,2); draw->AddText({p.x-10,p.y-24},pc,port?"P-":"P+"); }
        }
    }
    if (pending>=0) draw->AddLine(screen(d.terminal(pending)),io.MousePos,IM_COL32(255,220,110,255),2);
    if (palette>=0 && hovered) draw->AddText(io.MousePos,IM_COL32(255,220,110,255),typeName(static_cast<Kind>(palette)));
    draw->PopClipRect();
    return changed;
}
}
