#include "case_bridge.hpp"
#include "build/engine.inc"
#include <nlohmann/json.hpp>
#include <fstream>
#include <stdexcept>
using nlohmann::json;
using namespace SST::Prototypes::JFM;
namespace { bool capture=false; GpuMonteCarloRequest captured; }
GpuMonteCarloOutput gpuRunMonteCarlo(const GpuMonteCarloRequest& r) {
    if(capture && r.n_samples!=100) { captured=r; GpuMonteCarloOutput out;out.success=true;return out; }
    return originalGpuRunMonteCarlo(r);
}
GpuMonteCarloRequest loadCase(const std::string& path) {
    json j; std::ifstream(path)>>j;
    JFMCharacteristicRecord ch; auto data=std::make_shared<JFMCharacteristicData>();
    data->voltage=j.at("voltage_V").get<std::vector<double>>(); data->current=j.at("current_A").get<std::vector<double>>();ch.data=data;
    ch.info.temperatureK=j.at("temperature_K").get<double>();
    JFMPrefitState pre; pre.status="completed";pre.modelId=j["prefit"]["model"];
    pre.fitRange.lowerIndex=j["prefit"]["fit_range"]["lower_index"];pre.fitRange.upperIndex=j["prefit"]["fit_range"]["upper_index"];
    for(auto& [k,v]:j["prefit"]["parameters"].items()) pre.parameters[k].value=v["value"];
    ch.info.prefit=pre;
    JFMFitMonteCarloSettings s;const auto& cfg=j["settings"];
    s.fitMaxIterations=cfg["fit_max_iterations"];s.fitReducedChiSquaredTolerance=cfg["fit_reduced_chi2_tolerance"];
    s.monteCarloMaxIterations=cfg["mc_max_iterations"];s.monteCarloNoisePercent=cfg["mc_noise_percent"];
    s.monteCarloStartPerturbationPercent=cfg["mc_start_perturbation_percent"];s.monteCarloSeed=cfg["mc_seed"];
    s.autoCalibrateGpuSimplexIterations=cfg["auto_calibrate_gpu_simplex_iterations"];
    s.simplexCalibrationRuns=100;s.simplexCalibrationExtraIterations=cfg["simplex_calibration_extra_iterations"];
    s.monteCarloSamples=1000;
    for(auto& [k,v]:cfg["parameters"].items())s.parameters[k]={v["minimum"],v["maximum"],v["free"]};
    JFMFitState fit;
    if(j["fit"].is_null()) {
        auto f=RunJFMSimplexFit(ch,s,false);if(!f)throw std::runtime_error("JFM fit failed");fit=f->state;
        j["computed_fit"]={{"iterations",fit.iterations},{"converged",fit.converged},{"chi_squared",fit.chiSquared},{"warnings",fit.warnings}};
        for(auto& [k,v]:fit.parameters)j["computed_fit"]["parameters"][k]=v.value;
    } else {fit.modelId=j["fit"]["model"];for(auto& [k,v]:j["fit"]["parameters"].items())fit.parameters[k].value=v["value"];}
    capture=true;auto result=RunJFMMonteCarlo(ch,pre,fit,s);capture=false;
    if(!result||result->state.backend!="cuda")throw std::runtime_error("GPU request capture failed");
    const auto r=captured;
    j["request"]={{"model",int(r.model_type)},{"T_K",r.layout.T},{"n_total",r.layout.n_total},{"n_free",r.layout.n_free},{"dof",r.layout.dof},{"max_iter",r.nm_config.max_iter},{"reduced_chi2_tol",r.nm_config.reduced_chi2_tol},{"voltages_V",r.voltages},{"ideal_current_A",r.true_current}};
    for(int i=0;i<r.layout.n_total;++i)j["request"]["fixed_values"].push_back(r.layout.fixed_values[i]);
    for(int i=0;i<r.layout.n_free;++i){j["request"]["free_to_total"].push_back(r.layout.free_to_total[i]);j["request"]["min_bounds"].push_back(r.layout.min_bounds[i]);j["request"]["max_bounds"].push_back(r.layout.max_bounds[i]);}
    std::ofstream(path+".resolved.json")<<j.dump(2);
    // Exercise the actual engine's silent range fallback and logarithm domain handling.
    s.monteCarloSamples=4;s.autoCalibrateGpuSimplexIterations=false;s.monteCarloMaxIterations=25;
    pre.fitRange.lowerIndex=pre.fitRange.upperIndex=0;
    json diagnostics=json::array();
    for(bool negative:{false,true}) {
        if(negative){auto changed=std::make_shared<JFMCharacteristicData>(*data);changed->voltage={-0.5,-0.4,-0.3,-0.2,-0.1,0.,0.1,0.2,0.3,0.4};changed->current.assign(10,-1e-6);ch.data=changed;}
        for(bool gpu:{true,false}) {
            s.preferGpu=gpu;auto d=RunJFMMonteCarlo(ch,pre,fit,s);
            if(!d)throw std::runtime_error("robustness engine call failed");
            int nonpositive=0,nonfinite=0;double iterations=0;
            for(double x:d->idealCurrent){nonpositive+=x<=0;nonfinite+=!std::isfinite(x);}
            for(auto& x:d->result.samples)iterations+=x.iterations/double(s.monteCarloSamples);
            diagnostics.push_back({{"negative_voltages",negative},{"backend",d->state.backend},{"status",d->state.status},{"accepted",d->state.acceptedCount},{"samples",s.monteCarloSamples},{"warnings",d->state.warnings},{"points",d->voltage.size()},{"nonpositive_ideal",nonpositive},{"nonfinite_ideal",nonfinite},{"mean_iterations",iterations}});
        }
    }
    std::ofstream(path+".robustness.json")<<diagnostics.dump(2);
    return r;
}
