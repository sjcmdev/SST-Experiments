#include "CircuitDocument.h"
#include <nlohmann/json.hpp>
#include <algorithm>
#include <cctype>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <map>
#include <numeric>
#include <set>
#include <stdexcept>

namespace ccui {
const char* typeName(Kind k) {
    static const char* names[]{"R", "C", "L", "CPE", "W", "D", "S", "V", "I"};
    return names[static_cast<int>(k)];
}
const char* unit(Kind k) {
    static const char* units[]{"ohm", "F", "H", "S*s^n", "ohm/sqrt(s)", "Is [A]", "Is [A]", "V", "A"};
    return units[static_cast<int>(k)];
}
int CircuitDocument::add(Kind k, Point p, std::string name) {
    if (elements.size() >= 128) throw std::runtime_error("Maximum 128 elements");
    int id = nodes.empty() ? 0 : *std::max_element(nodes.begin(), nodes.end()) + 1;
    if (name.empty()) {
        int i = 0;
        do { name = std::string(typeName(k)) + std::to_string(i++); }
        while (std::any_of(elements.begin(), elements.end(), [&](const auto& e) { return e.name == name; }));
    }
    double value = 100, second = 1;
    switch (k) {
    case Kind::C: value = 1e-6; break;
    case Kind::L: value = 1e-3; break;
    case Kind::CPE: value = 1e-6; second = .8; break;
    case Kind::PN: value = 1e-12; break;
    case Kind::Schottky: value = 1e-8; break;
    case Kind::V: case Kind::I: value = 0; break;
    default: break;
    }
    elements.push_back({k, name, {id, id+1}, p, 0, value, second});
    nodes.push_back(id); nodes.push_back(id+1);
    return static_cast<int>(elements.size())-1;
}
void CircuitDocument::erase(int i) {
    auto endpoints = elements.at(i).nodes;
    auto removed = [&](int n) { return n == endpoints[0] || n == endpoints[1]; };
    std::erase_if(wires, [&](auto w) { return removed(w.a) || removed(w.b); });
    std::erase_if(nodes, removed);
    if (removed(ground)) ground = -1;
    for (int& n : port) if (removed(n)) n = -1;
    elements.erase(elements.begin()+i);
}
Point CircuitDocument::terminal(int node) const {
    for (const auto& e : elements) for (int t=0; t<2; ++t) if (e.nodes[t] == node) {
        Point d{t ? 40.f : -40.f, 0};
        for (int r=0; r<e.rotation; ++r) d = {-d.y, d.x};
        return {e.position.x+d.x, e.position.y+d.y};
    }
    throw std::runtime_error("Unknown terminal");
}
void CircuitDocument::validate() const {
    if (elements.size()>128 || nodes.size()!=elements.size()*2 || wires.size()>4096)
        throw std::runtime_error("Invalid document size");
    std::set<int> ids(nodes.begin(), nodes.end()), used;
    std::set<std::string> names;
    if (ids.size()!=nodes.size() || (!ids.empty() && (*ids.begin()<0 || *ids.rbegin()>1000000)))
        throw std::runtime_error("Invalid node IDs");
    for (const auto& e : elements) {
        if (static_cast<int>(e.kind)<0 || static_cast<int>(e.kind)>8 || e.rotation<0 || e.rotation>3 ||
            !std::isfinite(e.value) || !std::isfinite(e.secondary) ||
            !std::isfinite(e.position.x) || !std::isfinite(e.position.y) ||
            std::abs(e.position.x)>1e6 || std::abs(e.position.y)>1e6 || e.name.empty() || e.name.size()>64 ||
            !names.insert(e.name).second) throw std::runtime_error("Invalid element or duplicate name");
        if ((e.kind==Kind::PN || e.kind==Kind::Schottky) &&
            (!std::isfinite(e.cj0) || e.cj0<0 || !std::isfinite(e.vbi) || e.vbi<=0 ||
             !std::isfinite(e.m) || e.m<0 || e.m>1 || !std::isfinite(e.fc) || e.fc<0 || e.fc>=1 ||
             !std::isfinite(e.tau) || e.tau<0)) throw std::runtime_error("Invalid diode capacitance parameters");
        for (int n : e.nodes) if (!ids.contains(n) || !used.insert(n).second)
            throw std::runtime_error("Invalid element terminal");
    }
    for (auto w : wires) if (!ids.contains(w.a) || !ids.contains(w.b)) throw std::runtime_error("Invalid wire");
    if (ground!=-1 && !ids.contains(ground)) throw std::runtime_error("Invalid ground");
    for (int n : port) if (n!=-1 && !ids.contains(n)) throw std::runtime_error("Invalid measurement port");
}
void CircuitDocument::save(const std::string& path) const {
    validate();
    nlohmann::json j{{"version",1},{"nodes",nodes},{"ground",ground},{"port",port}};
    j["elements"] = nlohmann::json::array(); j["wires"] = nlohmann::json::array();
    for (const auto& e : elements) j["elements"].push_back({{"kind",static_cast<int>(e.kind)},
        {"name",e.name},{"nodes",e.nodes},{"x",e.position.x},{"y",e.position.y},
        {"rotation",e.rotation},{"value",e.value},{"secondary",e.secondary},{"Cj0",e.cj0},{"Vbi",e.vbi},{"m",e.m},{"FC",e.fc},{"tau",e.tau}});
    for (auto w : wires) j["wires"].push_back({w.a,w.b});
    // Write a sibling first: failed serialization/write never truncates the existing document.
    const auto temporary = path + ".tmp";
    { std::ofstream out(temporary); out.exceptions(std::ios::badbit|std::ios::failbit); out << j.dump(2); out.close(); }
    // Windows rename cannot replace a file; keep the old document as a backup until replacement succeeds.
    const auto backup = path + ".bak";
    bool exists = std::filesystem::exists(path);
    if (exists) { std::filesystem::copy_file(path,backup,std::filesystem::copy_options::overwrite_existing); std::filesystem::remove(path); }
    try { std::filesystem::rename(temporary,path); }
    catch (...) { if (exists) std::filesystem::copy_file(backup,path,std::filesystem::copy_options::overwrite_existing); throw; }
}
CircuitDocument CircuitDocument::load(const std::string& path) {
    if (std::filesystem::file_size(path)>1024*1024) throw std::runtime_error("Document exceeds 1 MiB");
    std::ifstream in(path); nlohmann::json j; in >> j;
    if (j.at("version")!=1) throw std::runtime_error("Unsupported document version");
    CircuitDocument d;
    d.nodes=j.at("nodes").get<std::vector<int>>(); d.ground=j.at("ground"); d.port=j.at("port").get<std::array<int,2>>();
    for (const auto& e : j.at("elements")) d.elements.push_back({static_cast<Kind>(e.at("kind").get<int>()),
        e.at("name"), e.at("nodes").get<std::array<int,2>>(), {e.at("x"),e.at("y")},e.at("rotation"),e.at("value"),e.at("secondary"),
        e.value("Cj0",0.0),e.value("Vbi",.7),e.value("m",.5),e.value("FC",.5),e.value("tau",0.0)});
    for (const auto& w : j.at("wires")) { if (w.size()!=2) throw std::runtime_error("Invalid wire"); d.wires.push_back({w.at(0),w.at(1)}); }
    d.validate(); return d;
}
std::vector<int> connectedNodes(const CircuitDocument& d) {
    std::vector<int> result(d.nodes.size()); std::iota(result.begin(),result.end(),0);
    for (auto w : d.wires) {
        auto a=std::find(d.nodes.begin(),d.nodes.end(),w.a)-d.nodes.begin();
        auto b=std::find(d.nodes.begin(),d.nodes.end(),w.b)-d.nodes.begin();
        int from=result[b], to=result[a];
        for (int& n : result) if (n==from) n=to;
    }
    return result;
}
namespace {
struct Tree { std::string name; bool parallel=false; std::vector<Tree> children; };
struct Parser {
    const std::string& s; size_t pos=0; int depth=0;
    void space() { while (pos<s.size() && std::isspace(static_cast<unsigned char>(s[pos]))) ++pos; }
    bool take(char c) { space(); if (pos<s.size() && s[pos]==c) { ++pos; return true; } return false; }
    Tree series() {
        if (++depth>32) throw std::runtime_error("Circuit string nesting exceeds 32");
        Tree t; t.children.push_back(atom()); while (take('-')) t.children.push_back(atom());
        --depth; if (t.children.size()==1) return std::move(t.children[0]); return t;
    }
    Tree atom() {
        space();
        if (take('p')) {
            if (!take('(')) throw std::runtime_error("Expected p(...)");
            Tree t; t.parallel=true; t.children.push_back(series());
            if (!take(',')) throw std::runtime_error("Parallel needs at least two branches");
            do { t.children.push_back(series()); } while (take(','));
            if (!take(')')) throw std::runtime_error("Expected closing parenthesis");
            return t;
        }
        size_t start=pos;
        while (pos<s.size() && std::isalpha(static_cast<unsigned char>(s[pos]))) ++pos;
        size_t digits=pos;
        while (pos<s.size() && std::isdigit(static_cast<unsigned char>(s[pos]))) ++pos;
        if (digits==start || pos==digits) throw std::runtime_error("Expected element type and index, e.g. R0");
        return {s.substr(start,pos-start)};
    }
};
Kind nameKind(const std::string& name) {
    auto prefix=name.substr(0,name.find_first_of("0123456789"));
    for (int i=0;i<=8;++i) if (prefix==typeName(static_cast<Kind>(i))) return static_cast<Kind>(i);
    throw std::runtime_error("Unknown element type: "+prefix);
}
Point extent(const Tree& t) {
    if (t.children.empty()) return {120,100};
    Point p{};
    for (const auto& c : t.children) { auto s=extent(c);
        if (t.parallel) { p.x=std::max(p.x,s.x); p.y+=s.y; }
        else { p.x+=s.x; p.y=std::max(p.y,s.y); }
    } return p;
}
std::array<int,2> layout(const Tree& t, CircuitDocument& d, Point p) {
    if (t.children.empty()) { int i=d.add(nameKind(t.name),{p.x+60,p.y+40},t.name); return d.elements[i].nodes; }
    std::array<int,2> ends{-1,-1}; int last=-1;
    for (const auto& c : t.children) {
        auto e=layout(c,d,p);
        if (ends[0]<0) ends=e;
        else if (t.parallel) { d.wires.push_back({ends[0],e[0]}); d.wires.push_back({ends[1],e[1]}); }
        else { d.wires.push_back({last,e[0]}); ends[1]=e[1]; }
        last=e[1]; auto s=extent(c); if (t.parallel) p.y+=s.y; else p.x+=s.x;
    } return ends;
}
}
CircuitDocument importString(const std::string& s) {
    if (s.size()>4096) throw std::runtime_error("Circuit string too long");
    Parser parser{s}; auto tree=parser.series(); parser.space();
    if (parser.pos!=s.size()) throw std::runtime_error("Unexpected text at position "+std::to_string(parser.pos));
    CircuitDocument d; d.port=layout(tree,d,{40,40}); d.ground=d.port[1]; d.validate(); return d;
}
std::string exportString(const CircuitDocument& d) {
    d.validate(); auto groups=connectedNodes(d);
    auto node=[&](int n) { auto i=std::find(d.nodes.begin(),d.nodes.end(),n); if (i==d.nodes.end()) throw std::runtime_error("Set both port terminals"); return groups[i-d.nodes.begin()]; };
    int positive=node(d.port[0]), negative=node(d.port[1]);
    struct Edge { int a,b; std::string s; bool parallel=false; };
    std::vector<Edge> edges;
    for (const auto& e : d.elements) {
        if (e.kind==Kind::V || e.kind==Kind::I || e.kind==Kind::PN || e.kind==Kind::Schottky)
            throw std::runtime_error("String export supports passive R/C/L/CPE/W circuits");
        if (nameKind(e.name)!=e.kind || e.name.find_first_of("0123456789")==std::string::npos ||
            e.name.find_first_not_of("0123456789",e.name.find_first_of("0123456789"))!=std::string::npos)
            throw std::runtime_error("Element names must match their type and index");
        int a=node(e.nodes[0]),b=node(e.nodes[1]);
        if (a==b) throw std::runtime_error("Cannot export a shorted element");
        edges.push_back({a,b,e.name});
    }
    bool changed=true;
    while (changed && edges.size()>1) {
        changed=false;
        for (size_t i=0;i<edges.size() && !changed;++i) for (size_t j=i+1;j<edges.size();++j)
            if ((edges[i].a==edges[j].a && edges[i].b==edges[j].b) || (edges[i].a==edges[j].b && edges[i].b==edges[j].a)) {
                auto branch=[](const Edge& e) { return e.parallel ? e.s.substr(2,e.s.size()-3) : e.s; };
                edges[i].s="p("+branch(edges[i])+","+branch(edges[j])+")"; edges[i].parallel=true;
                edges.erase(edges.begin()+j); changed=true; break;
            }
        if (changed) continue;
        for (int n : groups) {
            if (n==positive || n==negative) continue;
            std::vector<size_t> incident;
            for (size_t i=0;i<edges.size();++i) if (edges[i].a==n || edges[i].b==n) incident.push_back(i);
            if (incident.size()!=2) continue;
            size_t i=incident[0],j=incident[1]; auto a=edges[i],b=edges[j];
            edges[i]={a.a==n?a.b:a.a,b.a==n?b.b:b.a,a.s+"-"+b.s};
            edges.erase(edges.begin()+j); changed=true; break;
        }
    }
    if (edges.size()!=1 || !((edges[0].a==positive && edges[0].b==negative) || (edges[0].b==positive && edges[0].a==negative)))
        throw std::runtime_error("Circuit is not series/parallel reducible between the port terminals");
    return edges[0].s;
}
}
