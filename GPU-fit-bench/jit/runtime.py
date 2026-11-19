"""Headless experimental CPU/CUDA runner; Python stdlib + existing NumPy.

NVRTC/module lifecycle is a Python adaptation of GPU-integration's KernelManager:
create, compile, collect log, get binary, destroy program, load module, get functions.
G4b adds model-only LTO, a mapped atomic disk cache and context-owned modules.
"""
import ctypes as C
import hashlib
from functools import cache as memoize
import json
import mmap
import os
from pathlib import Path
import tempfile
import time

import numpy as np
from model import ModelError, ROOT, parse, source, split_source


class JitError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Layout(C.Structure):
    _fields_ = [('n_total', C.c_int), ('n_free', C.c_int), ('free_to_total', C.c_int*8),
                ('fixed_values', C.c_double*8), ('min_bounds', C.c_double*8),
                ('max_bounds', C.c_double*8), ('T', C.c_double), ('dof', C.c_int)]


class Result(C.Structure):
    _fields_ = [('p', C.c_double*8), ('chi', C.c_double), ('gradient', C.c_double),
                ('relative_change', C.c_double), ('step', C.c_double),
                ('iterations', C.c_int), ('status', C.c_int)]


RESULT_DTYPE = np.dtype([('p', '<f8', (8,)), ('chi', '<f8'), ('gradient', '<f8'),
                         ('relative_change', '<f8'), ('step', '<f8'), ('iterations', '<i4'), ('status', '<i4')])
assert RESULT_DTYPE.itemsize == C.sizeof(Result)


def layout(desc):
    parse(desc)
    out = Layout(); out.n_total = len(desc['parameters']); out.T = desc['T_K']
    for i, p in enumerate(desc['parameters']):
        out.fixed_values[i] = p['value']
        if p['free']:
            j = out.n_free; out.n_free += 1
            out.free_to_total[j] = i; out.min_bounds[j] = p['min']; out.max_bounds[j] = p['max']
    return out


def vector(value):
    a = np.ascontiguousarray(value, dtype=np.float64)
    if a.ndim != 1 or not a.size or not np.isfinite(a).all():
        raise JitError('invalid_input', 'nonempty finite vector required')
    return a


def inputs(desc, v, p):
    v, p = vector(v), vector(p)
    if p.size != len(desc['parameters']):
        raise JitError('invalid_input', 'parameter vector size')
    return v, p


class CPU:
    def __init__(self, desc, build=ROOT/'build', builtin=False):
        self.desc, self.layout = desc, layout(desc)
        path = Path(build)/('builtin.dll' if builtin else desc['id']+'.dll')
        self.dll = C.CDLL(str(path))
        ptr = C.c_void_p
        self.dll.evaluate.argtypes = [C.c_int, C.POINTER(Layout), ptr, ptr, C.c_int, ptr, ptr]
        self.dll.batch_fit.argtypes = [C.c_int, C.POINTER(Layout), ptr, ptr, C.c_int, C.c_int, C.c_uint64, C.c_double, ptr]

    def evaluate(self, voltages_V, parameters):
        v, p = inputs(self.desc, voltages_V, parameters)
        out = np.zeros(v.size); jac = np.zeros((v.size, 8))
        self.dll.evaluate(self.desc.get('model', 3), C.byref(self.layout), v.ctypes.data, p.ctypes.data,
                          v.size, out.ctypes.data, jac.ctypes.data)
        if not np.isfinite(out).all() or not np.isfinite(jac).all():
            raise JitError('model_domain', 'nonfinite current/Jacobian')
        return out, jac

    def fit(self, voltages_V, currents_A, seed=1, perturbation_percent=0):
        v, y = fit_inputs(voltages_V, currents_A, seed, perturbation_percent)
        out = np.zeros(y.shape[0], dtype=RESULT_DTYPE)
        self.dll.batch_fit(self.desc.get('model', 3), C.byref(self.layout), v.ctypes.data, y.ctypes.data,
                          v.size, len(out), seed, perturbation_percent, out.ctypes.data)
        return out


def fit_inputs(v, y, seed, pct):
    v = vector(v); y = np.ascontiguousarray(y, dtype=np.float64)
    if y.ndim != 2 or y.shape[1] != v.size or not len(y) or not np.isfinite(y).all() or not (y > 0).all() or (y == 1).any():
        raise JitError('invalid_input', 'positive current matrix [samples, voltages], I != 1 A required by inherited objective')
    if type(seed) is not int or not 0 <= seed < 2**64 or not np.isfinite(pct) or not 0 <= pct <= 100:
        raise JitError('invalid_input', 'invalid seed/start perturbation')
    return v, y


def bind(dll, name, args):
    fn = getattr(dll, name); fn.argtypes = args; fn.restype = C.c_int
    return fn


class CUDA:
    def __init__(self):
        begin = time.perf_counter()
        # shortcut: retain experiment modules until clear_modules(); add eviction for G5 workers.
        self.modules = {}
        self.sources = {}
        self.driver = C.WinDLL('nvcuda.dll')
        cuda = Path(os.environ.get('CUDA_PATH', 'C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.6'))
        self.search = os.add_dll_directory(str(cuda/'bin'))
        self.rtc = C.WinDLL(str(cuda/'bin/nvrtc64_120_0.dll'))
        P = C.c_void_p; I = C.c_int; U = C.c_uint64; S = C.c_size_t
        signatures = {
            'cuInit': [C.c_uint], 'cuDeviceGet': [C.POINTER(I), I],
            'cuDeviceGetName': [P, I, I], 'cuDriverGetVersion': [C.POINTER(I)],
            'cuDeviceComputeCapability': [C.POINTER(I), C.POINTER(I), I],
            'cuDevicePrimaryCtxRetain': [C.POINTER(P), I], 'cuCtxSetCurrent': [P],
            'cuCtxSynchronize': [], 'cuModuleLoadData': [C.POINTER(P), P],
            'cuModuleGetFunction': [C.POINTER(P), P, C.c_char_p], 'cuModuleUnload': [P],
            'cuFuncGetAttribute': [C.POINTER(I), I, P],
            'cuMemAlloc_v2': [C.POINTER(U), S], 'cuMemFree_v2': [U],
            'cuMemcpyHtoD_v2': [U, P, S], 'cuMemcpyDtoH_v2': [P, U, S],
            'cuLaunchKernel': [P, C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_uint, P, C.POINTER(P), P],
        }
        for name, args in signatures.items(): setattr(self, name, bind(self.driver, name, args))
        rtc_sigs = {'nvrtcVersion': [C.POINTER(I), C.POINTER(I)],
                    'nvrtcCreateProgram': [C.POINTER(P), C.c_char_p, C.c_char_p, I, P, P],
                    'nvrtcCompileProgram': [P, I, C.POINTER(C.c_char_p)],
                    'nvrtcGetProgramLogSize': [P, C.POINTER(S)], 'nvrtcGetProgramLog': [P, P],
                    'nvrtcGetCUBINSize': [P, C.POINTER(S)], 'nvrtcGetCUBIN': [P, P],
                    'nvrtcGetLTOIRSize': [P, C.POINTER(S)], 'nvrtcGetLTOIR': [P, P],
                    'nvrtcDestroyProgram': [C.POINTER(P)]}
        for name, args in rtc_sigs.items(): setattr(self, name, bind(self.rtc, name, args))
        dlls_loaded = time.perf_counter()
        self.check(self.cuInit(0)); dev = I(); self.check(self.cuDeviceGet(C.byref(dev), 0))
        name = C.create_string_buffer(128); self.check(self.cuDeviceGetName(name, len(name), dev))
        self.device_name = name.value.decode()
        driver = I(); self.check(self.cuDriverGetVersion(C.byref(driver))); self.driver_version = driver.value
        major, minor = I(), I(); self.check(self.cuDeviceComputeCapability(C.byref(major), C.byref(minor), dev))
        if (major.value, minor.value) != (8, 9): raise JitError('unsupported_arch', 'this experiment targets sm_89')
        context_begin = time.perf_counter()
        ctx = P(); self.check(self.cuDevicePrimaryCtxRetain(C.byref(ctx), dev)); self.check(self.cuCtxSetCurrent(ctx))
        context_ready = time.perf_counter()
        self.context = ctx
        self.check(self.nvrtcVersion(C.byref(major), C.byref(minor)), 'nvrtc_error')
        self.version = [major.value, minor.value]
        self.init_ms = (time.perf_counter()-begin)*1000
        self.init_phases = dict(dll_ms=(dlls_loaded-begin)*1000,
            driver_device_ms=(context_begin-dlls_loaded)*1000, context_ms=(context_ready-context_begin)*1000)
        self.linker = None
        self.cuda_path = cuda

    @staticmethod
    def check(result, code='cuda_error'):
        if result: raise JitError(code, f'{code}: {result}')

    def compile(self, text, options):
        begin = time.perf_counter()
        program = C.c_void_p()
        self.check(self.nvrtcCreateProgram(C.byref(program), text.encode(), b'current.cu', 0, None, None), 'nvrtc_error')
        try:
            opts = (C.c_char_p*len(options))(*(x.encode() for x in options))
            result = self.nvrtcCompileProgram(program, len(options), opts)
            size = C.c_size_t(); self.check(self.nvrtcGetProgramLogSize(program, C.byref(size)), 'nvrtc_error')
            log = C.create_string_buffer(size.value)
            self.check(self.nvrtcGetProgramLog(program, log), 'nvrtc_error')
            self.compile_log = log.value.decode(errors='replace')
            if result: raise JitError('compile_error', log.value.decode(errors='replace'))
            kind = 'LTOIR' if '-dlto' in options else 'CUBIN'
            self.check(getattr(self, 'nvrtcGet'+kind+'Size')(program, C.byref(size)), 'nvrtc_error')
            blob = C.create_string_buffer(size.value)
            self.check(getattr(self, 'nvrtcGet'+kind)(program, blob), 'nvrtc_error')
            self.last_compile = dict(nvrtc_ms=(time.perf_counter()-begin)*1000, link_ms=0.)
            return blob.raw
        finally:
            self.nvrtcDestroyProgram(C.byref(program))

    def link(self, model_ir, solver):
        begin = time.perf_counter()
        if self.linker is None:
            self.linker = C.WinDLL(str(self.cuda_path/'bin/nvJitLink_120_0.dll'))
            P, S = C.c_void_p, C.c_size_t
            signatures = {'Create': [C.POINTER(P), C.c_uint, C.POINTER(C.c_char_p)],
                'Destroy': [C.POINTER(P)], 'AddData': [P, C.c_int, P, S, C.c_char_p],
                'Complete': [P], 'GetLinkedCubinSize': [P, C.POINTER(S)], 'GetLinkedCubin': [P, P],
                'GetErrorLogSize': [P, C.POINTER(S)], 'GetErrorLog': [P, P],
                'GetInfoLogSize': [P, C.POINTER(S)], 'GetInfoLog': [P, P]}
            for name, args in signatures.items():
                setattr(self, 'link'+name, bind(self.linker, '__nvJitLink'+name+'_12_6', args))
        handle = C.c_void_p()
        options = (C.c_char_p*4)(b'-arch=sm_89', b'-lto', b'-fma=0', b'-verbose')
        self.check(self.linkCreate(C.byref(handle), len(options), options), 'link_error')
        try:
            for blob, kind, name in ((model_ir, 3, b'model'), (solver, 4, b'lm425')):
                self.check(self.linkAddData(handle, kind, blob, len(blob), name), 'link_error')
            result = self.linkComplete(handle)
            if result:
                size = C.c_size_t(); self.linkGetErrorLogSize(handle, C.byref(size))
                log = C.create_string_buffer(size.value); self.linkGetErrorLog(handle, log)
                raise JitError('link_error', log.value.decode(errors='replace'))
            size = C.c_size_t(); self.check(self.linkGetLinkedCubinSize(handle, C.byref(size)), 'link_error')
            blob = C.create_string_buffer(size.value)
            self.check(self.linkGetLinkedCubin(handle, blob), 'link_error')
            self.check(self.linkGetInfoLogSize(handle, C.byref(size)), 'link_error')
            log = C.create_string_buffer(size.value)
            self.check(self.linkGetInfoLog(handle, log), 'link_error')
            self.link_log = log.value.decode(errors='replace')
            self.last_compile['link_ms'] = (time.perf_counter()-begin)*1000
            return blob.raw
        finally:
            self.linkDestroy(C.byref(handle))

    def clear_modules(self):
        for module, _ in self.modules.values(): self.check(self.cuModuleUnload(module))
        self.modules.clear()

    def load(self, blob):
        module = C.c_void_p(); data = C.c_char_p(blob) if isinstance(blob, bytes) else blob
        begin = time.perf_counter()
        self.check(self.cuModuleLoadData(C.byref(module), C.cast(data, C.c_void_p)))
        loaded = time.perf_counter()
        try:
            functions = {}
            for name in ('evaluate', 'batch_fit', 'noise'):
                fn = C.c_void_p(); self.check(self.cuModuleGetFunction(C.byref(fn), module, name.encode()))
                functions[name] = fn
            self.last_load = dict(module_load_ms=(loaded-begin)*1000,
                                  function_lookup_ms=(time.perf_counter()-loaded)*1000)
            return module, functions
        except Exception:
            self.cuModuleUnload(module)
            raise

    def launch(self, fn, count, args):
        ptrs = (C.c_void_p*len(args))(*(C.addressof(a) for a in args))
        begin = time.perf_counter()
        self.check(self.cuLaunchKernel(fn, (count+127)//128, 1, 1, 128, 1, 1, 0, None, ptrs, None))
        launched = time.perf_counter()
        self.check(self.cuCtxSynchronize())
        self.last_launch = dict(launch_api_ms=(launched-begin)*1000,
                                synchronize_ms=(time.perf_counter()-launched)*1000)


OPTIONS = ['--gpu-architecture=sm_89', '--std=c++17', '--fmad=false']


def digest(data): return hashlib.sha256(data).hexdigest()


@memoize
def cache_identity(text, options, version, solver):
    identity = dict(arch='sm_89', nvrtc_version=list(version), source_sha256=digest(text.encode()),
                    options_sha256=digest(json.dumps(options).encode()))
    if solver is not None:
        identity.update(solver_sha256=digest(solver), linker='12.6-lto-fma=0')
    return identity, digest(json.dumps(identity, sort_keys=True).encode())


@memoize
def solver_binary(path): return Path(path).read_bytes()


def cached_module(cuda, text, cache=ROOT/'cache', options=OPTIONS, lto=None, resident=False):
    begin = time.perf_counter()
    solver = solver_binary(str(Path(lto).resolve())) if lto else None
    identity, key = cache_identity(text, tuple(options), tuple(cuda.version), solver)
    path = Path(cache)/(key+'.cubin')
    memory_key = (str(path.resolve()), key)
    if resident and memory_key in cuda.modules:
        module, functions = cuda.modules[memory_key]
        elapsed = (time.perf_counter()-begin)*1000
        return module, functions, dict(hit=True, resident=True, key=key, elapsed_ms=elapsed,
            cache_key_ms=elapsed, cache_read_ms=0., cache_validate_ms=0.,
            module_load_ms=0., function_lookup_ms=0., cache_unmap_ms=0.)
    identified = time.perf_counter()
    try:
        with path.open('rb') as file:
            entry = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_COPY) if path.stat().st_size else None
    except FileNotFoundError:
        entry = None
    if entry is not None:
        try:
            read = time.perf_counter()
            offset = entry.find(b'\n')+1
            if not offset: raise ValueError('missing header')
            meta = json.loads(entry[:offset-1])
            view = memoryview(entry)[offset:]
            try: checksum = digest(view)
            finally: view.release()
            if meta['identity'] != identity or meta['sha256'] != checksum: raise ValueError('checksum/identity')
            validated = time.perf_counter()
            pointer = C.c_void_p(C.addressof(C.c_char.from_buffer(entry, offset)))
            module, functions = cuda.load(pointer)
            if resident: cuda.modules[memory_key] = (module, functions)
            closing = time.perf_counter(); entry.close(); entry = None
            unmap_ms = (time.perf_counter()-closing)*1000
            return module, functions, dict(hit=True, resident=False, key=key, elapsed_ms=(time.perf_counter()-begin)*1000,
                cache_key_ms=(identified-begin)*1000, cache_read_ms=(read-identified)*1000,
                cache_validate_ms=(validated-read)*1000, cache_unmap_ms=unmap_ms, **cuda.last_load)
        except (ValueError, KeyError, TypeError, JitError):
            entry.close(); entry = None
            path.unlink(missing_ok=True)
        finally:
            if entry is not None: entry.close()
    blob = cuda.compile(text, options)
    if solver is not None: blob = cuda.link(blob, solver)
    module, functions = cuda.load(blob)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = json.dumps(dict(identity=identity, sha256=digest(blob)), sort_keys=True).encode()+b'\n'
        fd, temporary = tempfile.mkstemp(prefix=key+'.', suffix='.tmp', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(header+blob); out.flush(); os.fsync(out.fileno())
            os.replace(temporary, path)
            # First-open latency on Windows belongs to cache population, not the next fit.
            priming = time.perf_counter()
            with path.open('rb') as entry: entry.read(1)
            prime_ms = (time.perf_counter()-priming)*1000
        finally:
            Path(temporary).unlink(missing_ok=True)
    except Exception:
        cuda.cuModuleUnload(module)
        raise
    if resident: cuda.modules[memory_key] = (module, functions)
    return module, functions, dict(hit=False, resident=False, key=key, elapsed_ms=(time.perf_counter()-begin)*1000,
                                   cache_prime_ms=prime_ms, **cuda.last_load, **cuda.last_compile)


class Buffer:
    def __init__(self, cuda, array):
        self.cuda, self.array = cuda, np.ascontiguousarray(array)
        self.ptr = C.c_uint64(); cuda.check(cuda.cuMemAlloc_v2(C.byref(self.ptr), self.array.nbytes))
        try: cuda.check(cuda.cuMemcpyHtoD_v2(self.ptr, self.array.ctypes.data, self.array.nbytes))
        except Exception:
            self.close(); raise

    def read(self):
        self.cuda.check(self.cuda.cuMemcpyDtoH_v2(self.array.ctypes.data, self.ptr, self.array.nbytes))
        return self.array.copy()

    def close(self):
        if self.ptr.value: self.cuda.cuMemFree_v2(self.ptr); self.ptr.value = 0


class GPU:
    def __init__(self, cuda, desc, binary=None, cache=ROOT/'cache', options=OPTIONS, lto=None):
        begin = time.perf_counter()
        self.cuda, self.desc, self.layout = cuda, desc, layout(desc)
        self.resident = binary is None
        if binary is None:
            source_key = (json.dumps(desc, sort_keys=True), bool(lto))
            if source_key not in cuda.sources:
                cuda.sources[source_key] = split_source(desc)[1] if lto else source(desc)
            text = cuda.sources[source_key]
            self.module, self.functions, self.timing = cached_module(cuda, text, cache, options, lto, resident=True)
            self.timing['request_ms'] = (time.perf_counter()-begin)*1000
        else:
            self.module, self.functions = cuda.load(Path(binary).read_bytes())
            self.timing = None

    def close(self):
        if self.module and not self.resident: self.cuda.cuModuleUnload(self.module)
        self.module = None

    def evaluate(self, voltages_V, parameters):
        v, p = inputs(self.desc, voltages_V, parameters)
        arrays = [v, p, np.zeros(v.size), np.zeros((v.size, 8))]
        buffers = []
        try:
            for a in arrays: buffers.append(Buffer(self.cuda, a))
            self.cuda.launch(self.functions['evaluate'], len(v), [C.c_int(self.desc.get('model', 3)), self.layout,
                             buffers[0].ptr, buffers[1].ptr, C.c_int(v.size), buffers[2].ptr, buffers[3].ptr])
            out, jac = buffers[2].read(), buffers[3].read()
            if not np.isfinite(out).all() or not np.isfinite(jac).all(): raise JitError('model_domain', 'nonfinite current/Jacobian')
            return out, jac
        finally:
            for b in buffers: b.close()

    def fit(self, voltages_V, currents_A, seed=1, perturbation_percent=0):
        v, y = fit_inputs(voltages_V, currents_A, seed, perturbation_percent)
        buffers = []
        try:
            for a in (v, y, np.zeros(len(y), dtype=RESULT_DTYPE)): buffers.append(Buffer(self.cuda, a))
            begin = time.perf_counter()
            self.cuda.launch(self.functions['batch_fit'], len(y), [C.c_int(self.desc.get('model', 3)), self.layout,
                             buffers[0].ptr, buffers[1].ptr, C.c_int(v.size), C.c_int(len(y)),
                             C.c_uint64(seed), C.c_double(perturbation_percent), buffers[2].ptr])
            out = buffers[2].read(); elapsed = (time.perf_counter()-begin)*1000
            return out, elapsed
        finally:
            for b in buffers: b.close()

    def noisy(self, ideal, samples, seed, fraction):
        buffers = []
        ideal = vector(ideal)
        try:
            for a in (ideal, np.zeros((samples, len(ideal)))): buffers.append(Buffer(self.cuda, a))
            self.cuda.launch(self.functions['noise'], samples*len(ideal), [buffers[0].ptr, buffers[1].ptr,
                             C.c_int(len(ideal)), C.c_int(samples), C.c_uint64(seed), C.c_double(fraction)])
            return buffers[1].read()
        finally:
            for b in buffers: b.close()


def operation(request, build=ROOT/'build'):
    """JSON in/out CPU operation; G5 will expose it through Core/nanobind."""
    try:
        desc = request['description']; cpu = CPU(desc, build)
        # Offline library must represent exactly this description, including fixed values.
        saved = json.loads((Path(build)/'generated'/f'{desc["id"]}.json').read_text())
        if saved != desc: raise ModelError('description differs from offline CPU build; regenerate/rebuild')
        if request['operation'] == 'evaluate':
            i, j = cpu.evaluate(request['voltages_V'], request['parameters'])
            return dict(ok=True, model_id=desc['id'], current_A=i.tolist(), jacobian_A_per_parameter=j[:, :len(desc['parameters'])].tolist())
        if request['operation'] == 'fit':
            r = cpu.fit(request['voltages_V'], request['currents_A'], request.get('seed', 1), request.get('perturbation_percent', 0))
            def finite(x): return float(x) if np.isfinite(x) else None
            return dict(ok=True, model_id=desc['id'], samples=[dict(sample_id=s, status=int(x['status']),
                        parameters=x['p'][:cpu.layout.n_free].tolist(), objective=finite(x['chi'])) for s, x in enumerate(r)])
        raise JitError('invalid_operation', 'expected evaluate or fit')
    except (ModelError, JitError, KeyError, ValueError, OSError) as e:
        return dict(ok=False, error=dict(code=getattr(e, 'code', 'invalid_input'), message=str(e)))


if __name__ == '__main__':
    import sys
    request = json.load(sys.stdin)
    print(json.dumps(operation(request), allow_nan=False))
