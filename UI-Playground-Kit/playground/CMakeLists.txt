cmake_minimum_required(VERSION 3.20)
project(SemiconductorUIPlayground LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(ui_layout STATIC src/LayoutModel.cpp)
target_include_directories(ui_layout PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/src)

include(CTest)
if(BUILD_TESTING)
  add_executable(layout_tests tests/layout_tests.cpp)
  target_link_libraries(layout_tests PRIVATE ui_layout)
  add_test(NAME layout_model COMMAND layout_tests)
endif()

option(UI_PLAYGROUND_BUILD_GUI "Build GLFW/OpenGL3 native Dear ImGui & ImPlot Playground" OFF)
if(UI_PLAYGROUND_BUILD_GUI)
  set(IMGUI_DIR "" CACHE PATH "Path to local Dear ImGui source directory (docking-enabled)")
  set(IMPLOT_DIR "" CACHE PATH "Path to local ImPlot source directory")
  if(NOT EXISTS "${IMGUI_DIR}/imgui.cpp")
    message(FATAL_ERROR "Set -DIMGUI_DIR to existing vendored Dear ImGui sources")
  endif()
  if(NOT EXISTS "${IMPLOT_DIR}/implot.cpp")
    message(FATAL_ERROR "Set -DIMPLOT_DIR to existing vendored ImPlot sources")
  endif()
  find_package(glfw3 CONFIG REQUIRED)
  find_package(OpenGL REQUIRED)
  add_library(playground_imgui STATIC
    "${IMGUI_DIR}/imgui.cpp"
    "${IMGUI_DIR}/imgui_draw.cpp"
    "${IMGUI_DIR}/imgui_tables.cpp"
    "${IMGUI_DIR}/imgui_widgets.cpp"
    "${IMGUI_DIR}/imgui_demo.cpp"
    "${IMGUI_DIR}/backends/imgui_impl_glfw.cpp"
    "${IMGUI_DIR}/backends/imgui_impl_opengl3.cpp"
    "${IMPLOT_DIR}/implot.cpp"
    "${IMPLOT_DIR}/implot_items.cpp"
    "${IMPLOT_DIR}/implot_demo.cpp")
  target_include_directories(playground_imgui PUBLIC "${IMGUI_DIR}" "${IMGUI_DIR}/backends" "${IMPLOT_DIR}")
  target_link_libraries(playground_imgui PUBLIC glfw OpenGL::GL)
  add_executable(ui_playground src/main.cpp)
  target_link_libraries(ui_playground PRIVATE ui_layout playground_imgui)
endif()
