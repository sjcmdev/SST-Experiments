// Native UI Playground scaffold. Requires docking-enabled Dear ImGui and ImPlot.
// It intentionally demonstrates the *actual* interactive widgets in Run Mode;
// the small Design Mode is a starting editor, not a finished arbitrary ImGui builder.
#include "LayoutModel.hpp"
#include <imgui.h>
#include <imgui_impl_glfw.h>
#include <imgui_impl_opengl3.h>
#include <implot.h>
#include <GLFW/glfw3.h>
#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <unordered_map>
#include <vector>

namespace {
using namespace uipg;

struct VisualSettings {
  bool border{true};
  bool title{true};
  bool disabled{false};
  float rounding{6.0f};
  float padding{6.0f};
  ImVec4 background{0.141f, 0.125f, 0.106f, 1.0f};
};
struct ExampleState {
  float value{1.25f};
  float lower{0.0f};
  float upper{10.0f};
  bool enabled{true};
  int row{0};
};
struct App {
  std::vector<Section> sections = ExampleScene({800,600});
  std::unordered_map<int, VisualSettings> visuals;
  std::unordered_map<int, VisualSettings> kindDefaults;
  std::unordered_map<int, ExampleState> values;
  int selected{1};
  int nextId{4};
  bool designMode{true};
  bool showImGuiDemo{false};
  bool showImPlotDemo{false};
  bool approved{false};
  float grid{8.0f};
  Size canvas{800.0f, 600.0f};
  std::string status{"Sandbox ready. Design / Run toggles mouse editing vs live widget use."};
  Rect dragStart{};
  Rect resizeStart{};
};

const char* Name(Anchor a) {
  switch(a) {
    case Anchor::Start: return "Start";
    case Anchor::End: return "End";
    case Anchor::Stretch: return "Stretch";
    case Anchor::Proportional: return "Proportional";
  }
  return "Start";
}
const char* Name(ExampleKind k) {
  switch(k) {
    case ExampleKind::Parameters: return "Parameters";
    case ExampleKind::Table: return "Table";
    case ExampleKind::Plot: return "Plot";
    case ExampleKind::Buttons: return "Buttons";
  }
  return "Parameters";
}
Section* FindSection(App& a, int id) {
  for (auto& s : a.sections) if (s.id==id) return &s;
  return nullptr;
}

void SetTheme() {
  ImGui::StyleColorsDark();
  ImGuiStyle& s = ImGui::GetStyle();
  s.WindowRounding = 8.0f;
  s.FrameRounding = 6.0f;
  s.GrabRounding = 6.0f;
  s.PopupRounding = 8.0f;
  s.ScrollbarRounding = 8.0f;
  s.TabRounding = 6.0f;
  s.WindowPadding = ImVec2(12.0f, 10.0f);
  s.FramePadding = ImVec2(9.0f, 5.0f);
  s.ItemSpacing = ImVec2(8.0f, 7.0f);
  s.Colors[ImGuiCol_WindowBg] = ImVec4(0.067f,0.063f,0.055f,1.0f);
  s.Colors[ImGuiCol_ChildBg] = ImVec4(0.098f,0.090f,0.082f,1.0f);
  s.Colors[ImGuiCol_FrameBg] = ImVec4(0.141f,0.125f,0.106f,1.0f);
  s.Colors[ImGuiCol_Text] = ImVec4(0.949f,0.906f,0.847f,1.0f);
  s.Colors[ImGuiCol_TextDisabled] = ImVec4(0.663f,0.604f,0.545f,1.0f);
  s.Colors[ImGuiCol_Border] = ImVec4(0.227f,0.188f,0.157f,1.0f);
  s.Colors[ImGuiCol_Button] = ImVec4(0.30f,0.24f,0.19f,1.0f);
  s.Colors[ImGuiCol_ButtonHovered] = ImVec4(0.48f,0.32f,0.18f,1.0f);
  s.Colors[ImGuiCol_ButtonActive] = ImVec4(0.61f,0.35f,0.13f,1.0f);
  s.Colors[ImGuiCol_Header] = ImVec4(0.941f,0.541f,0.141f,0.28f);
  s.Colors[ImGuiCol_HeaderHovered] = ImVec4(0.941f,0.541f,0.141f,0.36f);
  s.Colors[ImGuiCol_HeaderActive] = ImVec4(0.941f,0.541f,0.141f,0.44f);
  s.Colors[ImGuiCol_CheckMark] = ImVec4(0.941f,0.541f,0.141f,1.0f);
  s.Colors[ImGuiCol_SliderGrab] = ImVec4(0.82f,0.47f,0.16f,1.0f);
  s.Colors[ImGuiCol_SliderGrabActive] = ImVec4(0.941f,0.541f,0.141f,1.0f);
}

std::string YAMLQuoted(const std::string& input) {
  std::string out = "'";
  for (char c : input) {
    if (c=='\'') out += "''";
    else if (c=='\r' || c=='\n') out += ' ';
    else out += c;
  }
  return out + "'";
}

bool WriteScene(App& a, const std::filesystem::path& path, bool userApproved) {
  std::error_code ec;
  std::filesystem::create_directories(path.parent_path(),ec);
  if (ec) { a.status = "Cannot create export directory: " + ec.message(); return false; }
  const auto tmp = path.string()+".tmp";
  std::ofstream out(tmp, std::ios::trunc);
  if (!out) { a.status = "Cannot write preset: " + tmp; return false; }
  out << "schema_version: 1\n"
      << "kind: playground_scene\n"
      << "status: " << (userApproved ? "approved_local" : "draft") << "\n"
      << "user_approval_event: " << (userApproved ? "explicit_local_click" : "none") << "\n"
      << "target_application: 'SemiconductorStudio'\n"
      << "theme: 'dark-orange'\n"
      << "canvas_reference: {width: " << a.canvas.width << ", height: " << a.canvas.height << "}\n"
      << "sections:\n";
  for (const auto& s : a.sections) {
    const auto& v = a.visuals[s.id];
    out << "  - id: " << s.id << "\n"
        << "    label: " << YAMLQuoted(s.label) << "\n"
        << "    kind: " << YAMLQuoted(Name(s.kind)) << "\n"
        << "    horizontal_anchor: " << YAMLQuoted(Name(s.horizontal)) << "\n"
        << "    vertical_anchor: " << YAMLQuoted(Name(s.vertical)) << "\n"
        << "    rect: {x: " << s.authored.x << ", y: " << s.authored.y
        << ", width: " << s.authored.width << ", height: " << s.authored.height << "}\n"
        << "    margins: {left: " << s.left << ", right: " << s.right
        << ", top: " << s.top << ", bottom: " << s.bottom << "}\n"
        << "    ratio: {x: " << s.xRatio << ", y: " << s.yRatio
        << ", width: " << s.widthRatio << ", height: " << s.heightRatio << "}\n"
        << "    constraints: {min_width: " << s.minWidth << ", min_height: " << s.minHeight
        << ", snap: " << (s.snap?"true":"false") << ", override: "
        << (s.overrideConstraints?"true":"false") << "}\n"
        << "    visible: " << (s.visible?"true":"false") << "\n"
        << "    appearance: {rounding: " << v.rounding << ", padding: " << v.padding
        << ", border: " << (v.border?"true":"false")
        << ", title: " << (v.title?"true":"false") << "}\n";
  }
  out.flush();
  if (!out.good()) { a.status = "Preset write failed"; return false; }
  out.close();
  // Remove prior destination for portable platforms with no rename-overwrite support.
  std::filesystem::rename(tmp,path,ec);
  if (ec) {
    std::filesystem::remove(path,ec); ec.clear();
    std::filesystem::rename(tmp,path,ec);
  }
  if (ec) { a.status = "Preset move failed: " + ec.message(); return false; }
  a.status = "Saved " + path.string();
  return true;
}

bool WriteKindDefault(App& a, const Section& s) {
  const auto& v=a.visuals[s.id];
  const std::filesystem::path path=std::filesystem::path("exports") /
    (std::string("default-")+Name(s.kind)+".yaml");
  std::error_code ec;
  std::filesystem::create_directories(path.parent_path(),ec);
  if(ec) { a.status="Cannot create defaults dir: "+ec.message(); return false; }
  std::ofstream out(path);
  if(!out) { a.status="Cannot save default"; return false; }
  out << "schema_version: 1\nkind: local_type_preset\nstatus: approved_context\n"
      << "element_kind: " << YAMLQuoted(Name(s.kind)) << "\n"
      << "appearance: {rounding: " << v.rounding << ", padding: " << v.padding
      << ", border: " << (v.border?"true":"false")
      << ", title: " << (v.title?"true":"false")
      << ", disabled: " << (v.disabled?"true":"false") << "}\n";
  if(!out.good()) { a.status="Default write failed"; return false; }
  a.kindDefaults[static_cast<int>(s.kind)]=v;
  a.status="Saved local type default: "+path.string()+" (not integrated into apps)";
  return true;
}

void DrawLiveSection(App& a, Section& s, ImVec2 screen, Rect r) {
  auto& visual = a.visuals[s.id];
  auto& st = a.values[s.id];
  ImGui::SetCursorScreenPos(screen);
  ImGui::PushID(s.id);
  ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, visual.rounding);
  ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(visual.padding,visual.padding));
  ImGui::PushStyleColor(ImGuiCol_ChildBg, visual.background);
  ImGui::BeginChild("preview_content", ImVec2(r.width,r.height), visual.border);
  if (visual.title) ImGui::TextUnformatted(s.label.c_str());
  if (visual.disabled) ImGui::BeginDisabled();
  switch(s.kind) {
    case ExampleKind::Parameters:
      ImGui::SetNextItemWidth(-1);
      ImGui::InputFloat("Value", &st.value, 0.01f, 0.1f, "%.4f");
      ImGui::SetNextItemWidth(-1);
      ImGui::SliderFloat("Range", &st.value, st.lower, st.upper);
      ImGui::Checkbox("Enabled", &st.enabled);
      break;
    case ExampleKind::Table:
      if (ImGui::BeginTable("data", 3, ImGuiTableFlags_BordersInnerV |
            ImGuiTableFlags_RowBg | ImGuiTableFlags_Resizable |
            ImGuiTableFlags_ScrollY, ImVec2(0.0f, -1.0f))) {
        ImGui::TableSetupColumn("Index");
        ImGui::TableSetupColumn("Voltage (V)");
        ImGui::TableSetupColumn("Current (A)");
        ImGui::TableHeadersRow();
        for (int i = 0; i < 18; ++i) {
          ImGui::TableNextRow();
          ImGui::TableSetColumnIndex(0); ImGui::Text("%02d",i);
          ImGui::TableSetColumnIndex(1); ImGui::Text("%.3f",i*0.05);
          ImGui::TableSetColumnIndex(2); ImGui::Text("%.3e",1e-9*(1+i*i));
        }
        ImGui::EndTable();
      }
      break;
    case ExampleKind::Plot: {
      const std::array<double, 11> xs{0,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.0};
      const std::array<double, 11> ys{0.1,0.12,0.14,0.17,0.23,0.32,0.43,0.59,0.74,0.88,1.0};
      if (ImPlot::BeginPlot("I-V demo",ImVec2(-1,-1))) {
        ImPlot::SetupAxes("Voltage (V)", "Normalized current");
        ImPlot::PlotLine("Synthetic",xs.data(),ys.data(),static_cast<int>(xs.size()));
        ImPlot::EndPlot();
      }
      break;
    }
    case ExampleKind::Buttons:
      if (ImGui::Button("Apply")) a.status = "Demo Apply clicked";
      ImGui::SameLine();
      if (ImGui::Button("Reset")) st = {};
      ImGui::Checkbox("Enabled", &st.enabled);
      break;
  }
  if (visual.disabled) ImGui::EndDisabled();
  ImGui::EndChild();
  ImGui::PopStyleColor();
  ImGui::PopStyleVar(2);
  ImGui::PopID();
}

void DrawCanvas(App& a) {
  ImGui::Begin("Sandbox / Canvas");
  if (ImGui::RadioButton("Design", a.designMode)) a.designMode = true;
  ImGui::SameLine();
  if (ImGui::RadioButton("Run / Test", !a.designMode)) a.designMode = false;
  ImGui::SameLine();
  if (ImGui::Button("Add section")) {
    Section n;
    n.id = a.nextId++; n.label = "New section " + std::to_string(n.id);
    n.kind = ExampleKind::Buttons; n.authored={32,32,250,140};
    CommitRect(n,n.authored,a.canvas,a.grid);
    a.sections.push_back(n); a.selected=n.id; a.approved=false;
    if(a.kindDefaults.contains(static_cast<int>(n.kind)))
      a.visuals[n.id]=a.kindDefaults.at(static_cast<int>(n.kind));
  }
  ImGui::SameLine();
  if (ImGui::Button("Export draft YAML")) WriteScene(a,"exports/scene-draft.yaml",false);
  ImGui::Separator();
  ImVec2 avail = ImGui::GetContentRegionAvail();
  a.canvas = {std::max(avail.x,200.0f),std::max(avail.y,200.0f)};
  ImVec2 origin = ImGui::GetCursorScreenPos();
  ImGui::InvisibleButton("##canvas_surface", ImVec2(a.canvas.width,a.canvas.height));
  ImDrawList* dl = ImGui::GetWindowDrawList();
  dl->AddRectFilled(origin,ImVec2(origin.x+a.canvas.width,origin.y+a.canvas.height),
    IM_COL32(30,26,22,255));
  if(a.designMode) {
    for (float x=0;x<a.canvas.width;x+=a.grid)
      for (float y=0;y<a.canvas.height;y+=a.grid)
        dl->AddCircleFilled(ImVec2(origin.x+x,origin.y+y),0.6f,IM_COL32(75,65,57,135));
  }
  for (Section& s : a.sections) {
    if(!s.visible) continue;
    const Rect r = Resolve(s,a.canvas);
    const ImVec2 pos(origin.x+r.x,origin.y+r.y);
    const ImVec2 br(pos.x+r.width,pos.y+r.height);
    ImGui::PushID(s.id);
    if (a.designMode) {
      const bool selected = (a.selected==s.id);
      dl->AddRectFilled(pos,br,IM_COL32(41,34,27,255),6.0f);
      dl->AddRect(pos,br,selected?IM_COL32(240,140,47,255):IM_COL32(91,74,58,220),6.0f,0,selected?2.0f:1.0f);
      dl->AddText(ImVec2(pos.x+10,pos.y+9),IM_COL32(236,220,202,255),s.label.c_str());
      dl->AddText(ImVec2(pos.x+10,pos.y+29),IM_COL32(176,157,138,255),Name(s.kind));
      dl->AddText(ImVec2(pos.x+10,pos.y+48),IM_COL32(176,157,138,255),"Double-click? Use Run mode to test widgets");
      ImGui::SetCursorScreenPos(pos);
      ImGui::InvisibleButton("##drag",ImVec2(r.width,r.height));
      if(ImGui::IsItemClicked(0)) a.selected = s.id;
      if(!s.locked && ImGui::IsItemActivated()) a.dragStart = r;
      if(!s.locked && ImGui::IsItemActive() && ImGui::IsMouseDragging(0)) {
        const ImVec2 delta=ImGui::GetMouseDragDelta(0);
        Rect moved=a.dragStart;
        moved.x+=delta.x; moved.y+=delta.y;
        CommitRect(s,moved,a.canvas,a.grid); a.approved=false;
      }
      if (selected && !s.locked) {
        const ImVec2 grip(br.x-12,br.y-12);
        dl->AddRectFilled(grip,br,IM_COL32(240,140,47,255),2.0f);
        ImGui::SetCursorScreenPos(grip);
        ImGui::InvisibleButton("##resize",ImVec2(12,12));
        if(ImGui::IsItemActivated()) a.resizeStart = r;
        if(ImGui::IsItemActive() && ImGui::IsMouseDragging(0)) {
          const auto delta=ImGui::GetMouseDragDelta(0);
          Rect next=a.resizeStart;
          next.width+=delta.x; next.height+=delta.y;
          CommitRect(s,next,a.canvas,a.grid); a.approved=false;
        }
      }
    } else {
      DrawLiveSection(a,s,pos,r);
    }
    ImGui::PopID();
  }
  ImGui::End();
}

void AnchorCombo(const char* title, Anchor& anchor) {
  int selected=static_cast<int>(anchor);
  const char* options="Start\0End\0Stretch\0Proportional\0";
  if(ImGui::Combo(title,&selected,options)) anchor=static_cast<Anchor>(selected);
}

void DrawProperties(App& a) {
  ImGui::Begin("Appearance & Behavior");
  ImGui::TextUnformatted("Sections");
  for(auto& sec:a.sections) {
    if(ImGui::Selectable((sec.label+"##"+std::to_string(sec.id)).c_str(),a.selected==sec.id)) a.selected=sec.id;
  }
  ImGui::Separator();
  Section* s=FindSection(a,a.selected);
  if(!s) { ImGui::TextDisabled("Select a section on Canvas"); ImGui::End(); return; }
  auto& visual=a.visuals[s->id];
  ImGui::Text("Selected: %s",s->label.c_str());
  ImGui::TextDisabled("Source: local section override");
  bool changed=false;
  if (ImGui::CollapsingHeader("Layout & constraints",ImGuiTreeNodeFlags_DefaultOpen)) {
    Rect rect=Resolve(*s,a.canvas);
    changed |= ImGui::DragFloat("X", &rect.x,1.0f);
    changed |= ImGui::DragFloat("Y", &rect.y,1.0f);
    changed |= ImGui::DragFloat("Width", &rect.width,1.0f,80.0f,3000.0f);
    changed |= ImGui::DragFloat("Height", &rect.height,1.0f,60.0f,3000.0f);
    if(changed) CommitRect(*s,rect,a.canvas,a.grid);
    const Anchor oldX=s->horizontal,oldY=s->vertical;
    AnchorCombo("Horizontal",s->horizontal);
    AnchorCombo("Vertical",s->vertical);
    changed |= oldX!=s->horizontal||oldY!=s->vertical;
    changed |= ImGui::Checkbox("Snap to grid",&s->snap);
    changed |= ImGui::Checkbox("Override constraints",&s->overrideConstraints);
    changed |= ImGui::Checkbox("Locked",&s->locked);
    changed |= ImGui::Checkbox("Visible",&s->visible);
    ImGui::SliderFloat("Grid (px)",&a.grid,2.0f,24.0f,"%.0f");
  }
  if(ImGui::CollapsingHeader("Appearance",ImGuiTreeNodeFlags_DefaultOpen)) {
    changed |= ImGui::Checkbox("Border",&visual.border);
    changed |= ImGui::Checkbox("Section title",&visual.title);
    changed |= ImGui::Checkbox("Disable widgets",&visual.disabled);
    changed |= ImGui::SliderFloat("Rounding",&visual.rounding,0.0f,18.0f);
    changed |= ImGui::SliderFloat("Padding",&visual.padding,1.0f,20.0f);
    changed |= ImGui::ColorEdit4("Section background",&visual.background.x);
  }
  if(ImGui::CollapsingHeader("Example content")) {
    int k=static_cast<int>(s->kind);
    if(ImGui::Combo("Kind",&k,"Parameters\0Table\0Plot\0Buttons\0")) {
      s->kind=static_cast<ExampleKind>(k); changed=true;
    }
  }
  if(changed) a.approved=false;
  ImGui::Separator();
  if(ImGui::Button("Set local default for this type")) WriteKindDefault(a,*s);
  if(ImGui::Button("Reset local style to theme")) {
    visual=VisualSettings{}; a.approved=false;
  }
  ImGui::TextWrapped("Drag / resize in Design mode. Hover and interact with REAL controls in Run mode.");
  ImGui::End();
}

void DrawGallery(App& a) {
  ImGui::Begin("Demo Gallery");
  ImGui::TextUnformatted("Runnable examples");
  if(ImGui::Button("Open official ImGui demo")) a.showImGuiDemo=true;
  if(ImGui::Button("Open official ImPlot demo")) a.showImPlotDemo=true;
  ImGui::Separator();
  ImGui::TextWrapped("Scientific synthetic demos: parameters, editable fields, scrollable table, live interactive ImPlot plot.");
  if(ImGui::Button("Restore scientific demo scene")) {
    a.sections=ExampleScene(a.canvas);
    a.selected=1; a.nextId=4; a.approved=false;
    a.status="Scientific demo scene restored";
  }
  if(ImGui::Button("Add button actions example")) {
    Section s;
    s.id=a.nextId++;s.label="Actions example";s.kind=ExampleKind::Buttons;
    s.authored={24,320,280,145};CommitRect(s,s.authored,a.canvas,a.grid);
    a.sections.push_back(s);a.selected=s.id;a.approved=false;
    if(a.kindDefaults.contains(static_cast<int>(s.kind)))
      a.visuals[s.id]=a.kindDefaults.at(static_cast<int>(s.kind));
  }
  ImGui::Separator();
  ImGui::TextWrapped("Approved Gallery entry: pressing the button below is an explicit LOCAL approval event. It does not change global design preferences or the target app.");
  if(ImGui::Button("Approve this sandbox scene locally")) {
    a.approved = WriteScene(a,"exports/gallery-approved-scene.yaml",true);
    if(a.approved) a.status="Locally approved. App integration still requires a separate explicit request.";
  }
  ImGui::TextDisabled("Approval: %s",a.approved?"approved_local":"draft / edited");
  ImGui::TextWrapped("Known MVP limits: no YAML importer, undo/redo, screenshot automation, peer-edge guides or production app integration yet.");
  ImGui::End();
}

void DrawBottom(App& a) {
  ImGui::Begin("Playground Status");
  ImGui::TextWrapped("%s",a.status.c_str());
  ImGui::TextDisabled("Design Contract v2.3 | native sandbox scaffold | no automatic app code changes");
  ImGui::End();
}

} // namespace

int main() {
  if (!glfwInit()) { std::cerr << "Could not initialize GLFW\n"; return 1; }
#if defined(__APPLE__)
  const char* glsl = "#version 150";
  glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR,3);
  glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR,2);
  glfwWindowHint(GLFW_OPENGL_PROFILE,GLFW_OPENGL_CORE_PROFILE);
  glfwWindowHint(GLFW_OPENGL_FORWARD_COMPAT,GL_TRUE);
#else
  const char* glsl = "#version 130";
  glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR,3);
  glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR,0);
#endif
  GLFWwindow* window = glfwCreateWindow(1500,900,"UI Playground - SemiconductorStudio",nullptr,nullptr);
  if (!window) { glfwTerminate(); std::cerr << "Could not create native window\n"; return 2; }
  glfwMakeContextCurrent(window);
  glfwSwapInterval(1);
  IMGUI_CHECKVERSION();
  ImGui::CreateContext();
  ImPlot::CreateContext();
  ImGuiIO& io = ImGui::GetIO();
  io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard | ImGuiConfigFlags_DockingEnable;
  io.IniFilename = "playground-docking.ini";
  SetTheme();
  if (!ImGui_ImplGlfw_InitForOpenGL(window,true) || !ImGui_ImplOpenGL3_Init(glsl)) {
    ImPlot::DestroyContext();ImGui::DestroyContext();glfwDestroyWindow(window);glfwTerminate();
    return 3;
  }
  App a;
  while (!glfwWindowShouldClose(window)) {
    glfwPollEvents();
    ImGui_ImplOpenGL3_NewFrame();
    ImGui_ImplGlfw_NewFrame();
    ImGui::NewFrame();
    ImGui::DockSpaceOverViewport(0, ImGui::GetMainViewport());
    DrawCanvas(a);
    DrawProperties(a);
    DrawGallery(a);
    DrawBottom(a);
    if (a.showImGuiDemo) ImGui::ShowDemoWindow(&a.showImGuiDemo);
    if (a.showImPlotDemo) ImPlot::ShowDemoWindow(&a.showImPlotDemo);
    ImGui::Render();
    int w=0,h=0;
    glfwGetFramebufferSize(window,&w,&h);
    glViewport(0,0,w,h);
    glClearColor(0.067f,0.063f,0.055f,1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
    glfwSwapBuffers(window);
  }
  ImGui_ImplOpenGL3_Shutdown();
  ImGui_ImplGlfw_Shutdown();
  ImPlot::DestroyContext();
  ImGui::DestroyContext();
  glfwDestroyWindow(window);
  glfwTerminate();
  return 0;
}
