"""Headless experimental CPU/CUDA runner; Python stdlib + existing NumPy.

NVRTC/module lifecycle is a Python adaptation of GPU-integration's KernelManager:
create, compile, collect log, get binary, destroy program, load module, get functions.
G4 substitutes real-architecture cubin for PTX and adds an atomic disk cache.
"""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

import numpy as np
from model import ModelError, ROOT, parse, source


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
                    'nvrtcDestroyProgram': [C.POINTER(P)]}
        for name, args in rtc_sigs.items(): setattr(self, name, bind(self.rtc, name, args))
        self.check(self.cuInit(0)); dev = I(); self.check(self.cuDeviceGet(C.byref(dev), 0))
        name = C.create_string_buffer(128); self.check(self.cuDeviceGetName(name, len(name), dev))
        self.device_name = name.value.decode()
        driver = I(); self.check(self.cuDriverGetVersion(C.byref(driver))); self.driver_version = driver.value
        major, minor = I(), I(); self.check(self.cuDeviceComputeCapability(C.byref(major), C.byref(minor), dev))
        if (major.value, minor.value) != (8, 9): raise JitError('unsupported_arch', 'this experiment targets sm_89')
        ctx = P(); self.check(self.cuDevicePrimaryCtxRetain(C.byref(ctx), dev)); self.check(self.cuCtxSetCurrent(ctx))
        self.context = ctx
        self.check(self.nvrtcVersion(C.byref(major), C.byref(minor)), 'nvrtc_error')
        self.version = [major.value, minor.value]

    @staticmethod
    def check(result, code='cuda_error'):
        if result: raise JitError(code, f'{code}: {result}')

    def compile(self, text, options):
        program = C.c_void_p()
        self.check(self.nvrtcCreateProgram(C.byref(program), text.encode(), b'current.cu', 0, None, None), 'nvrtc_error')
        try:
            opts = (C.c_char_p*len(options))(*(x.encode() for x in options))
            result = self.nvrtcCompileProgram(program, len(options), opts)
            size = C.c_size_t(); self.check(self.nvrtcGetProgramLogSize(program, C.byref(size)), 'nvrtc_error')
            log = C.create_string_buffer(size.value)
            self.check(self.nvrtcGetProgramLog(program, log), 'nvrtc_error')
            if result: raise JitError('compile_error', log.value.decode(errors='replace'))
            self.check(self.nvrtcGetCUBINSize(program, C.byref(size)), 'nvrtc_error')
            blob = C.create_string_buffer(size.value)
            self.check(self.nvrtcGetCUBIN(program, blob), 'nvrtc_error')
            return blob.raw
        finally:
            self.nvrtcDestroyProgram(C.byref(program))

    def load(self, blob):
        module = C.c_void_p(); data = C.c_char_p(blob)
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
        self.check(self.cuLaunchKernel(fn, (count+127)//128, 1, 1, 128, 1, 1, 0, None, ptrs, None))
        self.check(self.cuCtxSynchronize())


OPTIONS = ['--gpu-architecture=sm_89', '--std=c++17', '--fmad=false']


def digest(data): return hashlib.sha256(data).hexdigest()


def cached_module(cuda, text, cache=ROOT/'cache', options=OPTIONS):
    begin = time.perf_counter()
    identity = dict(arch='sm_89', nvrtc_version=cuda.version, source_sha256=digest(text.encode()),
                    options_sha256=digest(json.dumps(options).encode()))
    key = digest(json.dumps(identity, sort_keys=True).encode()); path = Path(cache)/(key+'.cubin')
    identified = time.perf_counter()
    try:
        entry = path.read_bytes()
    except FileNotFoundError:
        entry = None
    if entry is not None:
        try:
            read = time.perf_counter()
            header, blob = entry.split(b'\n', 1)
            meta = json.loads(header)
            if meta['identity'] != identity or meta['sha256'] != digest(blob): raise ValueError('checksum/identity')
            validated = time.perf_counter()
            module, functions = cuda.load(blob)
            return module, functions, dict(hit=True, key=key, elapsed_ms=(time.perf_counter()-begin)*1000,
                cache_key_ms=(identified-begin)*1000, cache_read_ms=(read-identified)*1000,
                cache_validate_ms=(validated-read)*1000, **cuda.last_load)
        except (ValueError, KeyError, TypeError, JitError):
            path.unlink(missing_ok=True)
    blob = cuda.compile(text, options)
    module, functions = cuda.load(blob)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = json.dumps(dict(identity=identity, sha256=digest(blob)), sort_keys=True).encode()+b'\n'
        fd, temporary = tempfile.mkstemp(prefix=key+'.', suffix='.tmp', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(header+blob); out.flush(); os.fsync(out.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    except Exception:
        cuda.cuModuleUnload(module)
        raise
    return module, functions, dict(hit=False, key=key, elapsed_ms=(time.perf_counter()-begin)*1000, **cuda.last_load)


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
    def __init__(self, cuda, desc, binary=None, cache=ROOT/'cache', options=OPTIONS):
        self.cuda, self.desc, self.layout = cuda, desc, layout(desc)
        if binary is None:
            self.module, self.functions, self.timing = cached_module(cuda, source(desc), cache, options)
        else:
            self.module, self.functions = cuda.load(Path(binary).read_bytes())
            self.timing = None

    def close(self):
        if self.module: self.cuda.cuModuleUnload(self.module); self.module = None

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
