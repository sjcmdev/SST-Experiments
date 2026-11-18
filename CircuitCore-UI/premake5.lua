local core = "../../CircuitCore"
local vendor = "../vendor"

project "CircuitCore"
    location "."
    kind "StaticLib"
    language "C++"
    cppdialect "C++23"
    files { core .. "/src/**.cpp", core .. "/include/**.h" }
    includedirs { core .. "/include", core .. "/src" }
    targetdir "../build/bin/%{cfg.buildcfg}/%{prj.name}"
    objdir "../build/obj/%{cfg.buildcfg}/%{prj.name}"
    filter "configurations:Release"
        optimize "Speed"
    filter {}

project "CircuitCore-UI"
    location "."
    kind "ConsoleApp"
    language "C++"
    cppdialect "C++23"
    architecture "x86_64"
    targetdir "../build/bin/%{cfg.buildcfg}/%{prj.name}"
    objdir "../build/obj/%{cfg.buildcfg}/%{prj.name}"
    files {
        "src/**.h", "src/**.cpp",
        vendor .. "/imgui/imgui.cpp", vendor .. "/imgui/imgui_draw.cpp",
        vendor .. "/imgui/imgui_tables.cpp", vendor .. "/imgui/imgui_widgets.cpp",
        vendor .. "/imgui/backends/imgui_impl_glfw.cpp",
        vendor .. "/imgui/backends/imgui_impl_opengl3.cpp",
        vendor .. "/implot/implot.cpp", vendor .. "/implot/implot_items.cpp",
        vendor .. "/glad/src/glad.c"
    }
    includedirs {
        core .. "/include", "../../SST-Prototypes/Vendor/json/single_include",
        vendor .. "/imgui", vendor .. "/imgui/backends", vendor .. "/implot",
        vendor .. "/glad/include", vendor .. "/glfw/include"
    }
    links { "CircuitCore", "glfw3dll", "opengl32", "gdi32", "user32", "shell32" }
    libdirs { vendor .. "/glfw/lib-vc2022" }
    defines { "_CRT_SECURE_NO_WARNINGS", "NOMINMAX" }
    postbuildcommands { '{COPYFILE} "' .. path.getabsolute(vendor .. '/glfw/lib-vc2022/glfw3.dll') .. '" "%{cfg.targetdir}"' }
    filter "configurations:Debug"
        symbols "On"
    filter "configurations:Release"
        optimize "Speed"
        defines { "NDEBUG" }
    filter {}
