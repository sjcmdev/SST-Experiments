#include <glad/glad.h>
#include <GLFW/glfw3.h>
#include "imgui.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#include "implot.h"
#include "App.h"
#include <cstdio>
#include <string_view>

int main(int argc,char** argv) {
    if (argc>1 && std::string_view(argv[1])=="--self-test") return ccui::selfCheck();
    bool smoke=argc>1 && std::string_view(argv[1])=="--smoke-test";
    glfwSetErrorCallback([](int error,const char* description) { std::fprintf(stderr,"GLFW %d: %s\n",error,description); });
    if (!glfwInit()) return 1;
    glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR,3); glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR,3);
    glfwWindowHint(GLFW_OPENGL_PROFILE,GLFW_OPENGL_CORE_PROFILE);
    auto* window=glfwCreateWindow(1500,1000,"CircuitCore-UI",nullptr,nullptr);
    if (!window) { glfwTerminate(); return 1; }
    glfwMakeContextCurrent(window); glfwSwapInterval(1);
    if (!gladLoadGLLoader(reinterpret_cast<GLADloadproc>(glfwGetProcAddress))) { glfwDestroyWindow(window); glfwTerminate(); return 1; }
    IMGUI_CHECKVERSION(); ImGui::CreateContext(); ImPlot::CreateContext();
    ImGui::GetIO().ConfigFlags|=ImGuiConfigFlags_NavEnableKeyboard|ImGuiConfigFlags_DockingEnable;
    ImGui::GetIO().IniFilename=nullptr;
    ImGui::StyleColorsDark();
    bool glfwBackend=ImGui_ImplGlfw_InitForOpenGL(window,true);
    bool glBackend=ImGui_ImplOpenGL3_Init("#version 330");
    int exitCode=0;
    if (glfwBackend && glBackend) {
        ccui::App app; int frames=0;
        while (!glfwWindowShouldClose(window)) {
            glfwPollEvents(); ImGui_ImplOpenGL3_NewFrame(); ImGui_ImplGlfw_NewFrame(); ImGui::NewFrame();
            app.draw(); ImGui::Render();
            int width,height; glfwGetFramebufferSize(window,&width,&height); glViewport(0,0,width,height);
            glClearColor(.08f,.10f,.13f,1); glClear(GL_COLOR_BUFFER_BIT);
            ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData()); glfwSwapBuffers(window);
            ++frames;
            if (smoke && frames>=60) glfwSetWindowShouldClose(window,GLFW_TRUE);
        }
        std::printf("CircuitCore-UI: rendered %d frames, OpenGL %s\n",frames,glGetString(GL_VERSION));
    } else { std::fprintf(stderr,"Failed to initialize ImGui backends\n"); exitCode=1; }
    if (glBackend) ImGui_ImplOpenGL3_Shutdown();
    if (glfwBackend) ImGui_ImplGlfw_Shutdown();
    ImPlot::DestroyContext(); ImGui::DestroyContext(); glfwDestroyWindow(window); glfwTerminate();
    return exitCode;
}
