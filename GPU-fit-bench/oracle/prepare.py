"""Extract private JFM entry points verbatim; never edit product sources."""
import hashlib
import json
from pathlib import Path
import sys


def between(source, start, end):
    assert source.count(start) == source.count(end) == 1, (start, end)
    return source[source.index(start):source.index(end)]


if __name__ == "__main__":
    studio, build = map(Path, sys.argv[1:])
    analysis = studio / "SST-Prototypes/Prototypes/JFM/src/Analysis"
    cpu = (analysis / "JFMFitEngine.cpp").read_text(encoding="utf-8")
    gpu = (analysis / "Solver/gpu/gpu_backend.cu").read_text(encoding="utf-8")
    (build / "entrypoints.inc").write_text(
        between(cpu, "\t\tenum ParameterIndex", "\t\tstd::size_t IndexOf")
        + between(cpu, "\t\tdouble DiodeCurrent", "\t\tconst ModelSpec *FindModel")
        + between(gpu, "__global__ void evaluateCurrentKernel", "__global__ void addPercentNoiseKernel"),
        encoding="utf-8")
    paths = [analysis / "JFMFitEngine.cpp", analysis / "Solver/gpu/gpu_backend.cu",
             analysis / "Solver/gpu/diode_model_device.cuh", analysis / "Solver/gpu/gpu_types.hpp",
             analysis / "Solver/lambertw-gpu/lambert_w_device.cuh",
             studio / "SST-Libraries/SST-Physics/src/iv.cpp",
             studio / "SST-Libraries/SST-Physics/include/sst/physics/constants.hpp",
             studio / "SST-Libraries/SST-Math/src/lambert_w.cpp"]
    (build / "source_hashes.json").write_text(json.dumps(
        {str(p.relative_to(studio)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}, indent=2))
