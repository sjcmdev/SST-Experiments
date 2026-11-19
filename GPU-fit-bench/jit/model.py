"""Restricted formula AST -> CUDA/C++ value and symbolic forward Jacobian.

Expression emission adapts GPU-integration/src/code_gen.cpp: parenthesized
operators and round-trip double literals. Solver/math are read, never copied.
"""
import ast
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LM = ROOT.parent / 'lm'
STUDIO = ROOT.parents[2]
TYPES = STUDIO / 'SST-Prototypes/Prototypes/JFM/src/Analysis/Solver/gpu/gpu_types.hpp'


class ModelError(ValueError):
    code = 'invalid_model'


def parse(desc):
    try:
        params = desc['parameters']
        names = [p['name'] for p in params]
        if not (1 <= len(params) <= 8 and len(set(names)) == len(names)):
            raise ModelError('one to eight distinct parameters required')
        reserved = {'V', 'u', 'I_LW', 'T_K', 'kT_V', 'pow', 'exp', 'log'}
        for p in params:
            if not re.fullmatch('[A-Za-z][A-Za-z0-9_]*', p['name']) or p['name'] in reserved:
                raise ModelError('invalid parameter name')
            if type(p['free']) is not bool or not all(type(p[k]) in (int, float) and math.isfinite(p[k]) for k in ('value', 'min', 'max')):
                raise ModelError('finite parameter values and boolean mask required')
            if not p['min'] <= p['value'] <= p['max'] or (p['free'] and p['min'] >= p['max']):
                raise ModelError('invalid bounds/start')
        if not any(p['free'] for p in params) or type(desc['T_K']) not in (int, float) or not math.isfinite(desc['T_K']) or desc['T_K'] <= 0:
            raise ModelError('positive temperature and at least one free parameter required')
        if not re.fullmatch('[A-Za-z][A-Za-z0-9_]*', desc['id']) or desc['id'] == 'builtin':
            raise ModelError('invalid stable model ID')
        diode = ast.parse(desc['diode'], mode='eval').body
        if not (isinstance(diode, ast.Call) and isinstance(diode.func, ast.Name)
                and diode.func.id == 'diode_lw' and not diode.keywords and len(diode.args) == 5
                and all(isinstance(a, ast.Name) for a in diode.args)
                and [diode.args[0].id, diode.args[4].id] == ['V', 'T_K']
                and all(a.id in names for a in diode.args[1:4])):
            raise ModelError('expected diode_lw(V, I0_parameter, A_parameter, Rs_parameter, T_K)')
        for arg, positive in zip(diode.args[1:4], (True, True, False)):
            p = params[names.index(arg.id)]
            if p['min'] < 0 or (positive and p['min'] <= 0):
                raise ModelError('diode bounds outside physical domain')
        tree = ast.parse(desc['current_A'], mode='eval').body
        if len(list(ast.walk(tree))) > 256:
            raise ModelError('formula too large')
        def check(n):
            if isinstance(n, ast.Name) and n.id in names + list(reserved - {'pow', 'exp', 'log'}):
                return n.id
            if isinstance(n, ast.Constant) and type(n.value) in (float, int) and math.isfinite(n.value):
                return float(n.value)
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
                return check(n.operand) if isinstance(n.op, ast.UAdd) else ('neg', check(n.operand))
            if isinstance(n, ast.BinOp) and type(n.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
                return ({ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/'}[type(n.op)], check(n.left), check(n.right))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
                if n.func.id in ('exp', 'log', 'pow') and len(n.args) == (2 if n.func.id == 'pow' else 1):
                    return (n.func.id, *(check(a) for a in n.args))
            raise ModelError('only names, finite literals, + - * / pow exp log allowed')
        return check(tree), [a.id for a in diode.args[1:4]]
    except (KeyError, TypeError, SyntaxError, OverflowError, RecursionError) as e:
        raise ModelError(str(e)) from e


def op(kind, a, b=None):
    if kind == 'neg':
        return 0. if a == 0 else ('neg', a)
    if kind in ('+', '-') and b == 0: return a
    if kind == '+' and a == 0: return b
    if kind == '-' and a == 0: return op('neg', b)
    if kind == '*' and (a == 0 or b == 0): return 0.
    if kind == '*' and a == 1: return b
    if kind in ('*', '/') and b == 1: return a
    if kind == '/' and a == 0: return 0.
    return (kind, a, b)


def diff(n, x):
    if isinstance(n, (str, float)): return float(n == x)
    k, a, *rest = n
    da = diff(a, x)
    if k == 'neg': return op('neg', da)
    if k == 'exp': return op('*', n, da)
    if k == 'log': return op('/', da, a)
    b = rest[0]; db = diff(b, x)
    if k in ('+', '-'): return op(k, da, db)
    if k == '*': return op('+', op('*', da, b), op('*', a, db))
    if k == '/':
        left = op('*', n, da[2]) if isinstance(da, tuple) and da[0] == '*' and da[1] == a else op('/', da, b)
        # Same rounding as LM: linear shunt -u/Rsh^2; nonlinear -s2/Rsh2.
        right = op('/', op('*', a, db), op('*', b, b)) if a == 'u' else op('/', op('*', n, db), b)
        return op('-', left, right)
    if k == 'pow':
        left = op('*', op('*', b, ('pow', a, op('-', b, 1.))), da)
        right = op('*', op('*', n, ('logabs', a)), db)
        return op('+', left, right)
    raise ModelError('unknown AST node')


def emit(n, symbols=None):
    symbols = symbols or {}
    render = lambda value: emit(value, symbols)
    if isinstance(n, float): return repr(n)
    if isinstance(n, str): return symbols.get(n, n)
    k, a, *rest = n
    if k == 'neg': return '(-' + render(a) + ')'
    if k in ('exp', 'log'): return f'm{k}({render(a)},true)'
    if k == 'logabs': return f'({render(a)}==0?0:mlog(fabs({render(a)}),true))'
    b = rest[0]
    if k == 'pow': return f'mpow({render(a)},{render(b)},true)'
    return f'({render(a)}{k}{render(b)})'


def terms(n):
    if isinstance(n, tuple) and n[0] in ('+', '-'):
        return terms(n[1]) + [op('neg', t) if n[0] == '-' else t for t in terms(n[2])]
    return [n]


def generated_current(desc):
    tree, diode = parse(desc)
    params = desc['parameters']
    symbols = {p['name']: f'parameter_{i}' for i, p in enumerate(params)}
    expressions = {}
    def expression(node):
        if not isinstance(node, tuple): return emit(node, symbols)
        if node not in expressions:
            value = emit((node[0], *(expression(child) for child in node[1:])))
            name = f'expression_{len(expressions)}'
            expressions[node] = name
            code.append(f'double {name}={value};')
        return expressions[node]
    code = ['HD inline double current(GpuModelType,double v,const double* p,double,double* jac=nullptr,bool=false) {',
            f'constexpr double T={repr(float(desc["T_K"]))};', 'bool shared=true; double V=v,T_K=T,kT_V=K*T;']
    for i, p in enumerate(params):
        code.append(('double ' if p['free'] else 'constexpr double ') + f'{symbols[p["name"]]}=' + (f'p[{i}];' if p['free'] else repr(float(p['value']))+';'))
    code.append(f'double i0={symbols[diode[0]]},n={symbols[diode[1]]},rs={symbols[diode[2]]};')
    # Reuse the repaired G3b diode block, including the junction-zero branch.
    source = (LM/'solver.cuh').read_text()
    code.append('if(!(i0>0&&n>0&&rs>=0))return NAN;')
    code.append(source[source.index(' double a=n*K*T'):source.index(' if(nonlinear&&')])
    code.append('double I_LW=d;')
    leaves = terms(tree)
    values = ','.join(expression(t) for t in leaves)
    code.append(f'double values[{len(leaves)}]={{' + values + '};')
    code.append(f'double value=sum4(values,{len(leaves)}); if(jac) {{')
    code.append('double dd[3]={d/i0/(1+w),-d*u/(a*n*(1+w)),-d*d/(a*(1+w))};')
    code.append('double du[3]={-rs*dd[0],-rs*dd[1],-d/(1+w)};')
    for i, p in enumerate(params):
        derivative = diff(tree, p['name']) if p['free'] else 0.
        if p['free']:
            for j, name in enumerate(diode):
                if p['name'] == name:
                    derivative = op('+', op('+', op('*', diff(tree, 'I_LW'), f'dd[{j}]'),
                                              op('*', diff(tree, 'u'), f'du[{j}]')), derivative)
        value = expression(derivative)
        code.append(f'jac[{i}]={value};')
    code.append('} return value; }')
    return '\n'.join(code)


def source(desc, builtin=False, outline=True):
    parse(desc)
    solver = (LM/'solver.cuh').read_text()
    shared = (LM/'shared_math.cuh').read_text()
    variants = (LM/'variants.cuh').read_text()
    if not builtin:
        a, b = solver.index('HD inline double current('), solver.index('HD inline void full(')
        solver = solver[:a] + generated_current(desc) + '\n' + solver[b:]
        # Retain LM's expansion summation with enough storage for this formula.
        solver = solver.replace('double partial[4]', f'double partial[{max(4, len(terms(parse(desc)[0])))}]')
        tree, diode = parse(desc)
        names = [p['name'] for p in desc['parameters']]
        shunts = set()
        def find_shunts(node):
            if not isinstance(node, tuple): return
            if node[0] == '/' and isinstance(node[2], str) and node[2] in names:
                numerator = node[1]
                if numerator == 'u' or (isinstance(numerator, tuple) and numerator[0] == 'pow' and numerator[1] == 'u'):
                    if desc['parameters'][names.index(node[2])]['min'] > 0:
                        shunts.add(names.index(node[2]))
            for child in node[1:]: find_shunts(child)
        find_shunts(tree)
        logged = shunts | {names.index(diode[0]), names.index(diode[2])}
        choices = lambda indices: '||'.join(f'total=={i}' for i in sorted(indices)) or 'false'
        variants = re.sub(r'HD inline bool conductance\(int flags,int total\) \{[^\n]+',
                          f'HD inline bool conductance(int flags,int total) {{return (flags&CONDUCTANCE)&&({choices(shunts)});}}', variants)
        variants = re.sub(r'HD inline bool logarithmic\(int total\) \{[^\n]+',
                          f'HD inline bool logarithmic(int total) {{return {choices(logged)};}}', variants)
    text = '\n'.join((TYPES.read_text(), shared.join(solver.split('#include "shared_math.cuh"')), variants))
    text = re.sub(r'^#(?:include|pragma once|define HD).*$', '', text, flags=re.M)
    if not builtin and outline:
        # Avoid cloning the full model/Jacobian into every LM objective call site.
        text = text.replace('HD inline double current(', 'HD JIT_CURRENT double current(')
    text = text.replace('std::numeric_limits<double>::infinity()', 'JIT_INFINITY')
    text = re.sub(r'constexpr double (shared_inf|inf)\s*=\s*JIT_INFINITY;',
                  lambda m: '#ifdef __CUDACC_RTC__\n#define '+m[1]+' JIT_INFINITY\n#else\n'+m[0]+'\n#endif', text)
    preamble = '''#ifdef __CUDACC_RTC__
typedef unsigned long long uint64_t;
#define HD __device__
#define JIT_INFINITY __longlong_as_double(0x7ff0000000000000ULL)
#define NAN __longlong_as_double(0x7ff8000000000000ULL)
#else
#include <cmath>
#include <cstdint>
#include <limits>
#define JIT_INFINITY std::numeric_limits<double>::infinity()
using namespace std;
#ifdef __CUDACC__
#define HD __host__ __device__
#else
#define HD
#endif
#endif
'''
    if not builtin and outline:
        preamble += '''#ifdef __CUDACC_RTC__
#define JIT_CURRENT __noinline__
#else
#define JIT_CURRENT inline
#endif
'''
    wrappers = '''
using namespace lm;
#if defined(__CUDACC__) || defined(__CUDACC_RTC__)
extern "C" __global__ void evaluate(GpuModelType model,GpuParamLayout l,const double* v,const double* p,int m,double* out,double* jac) {
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i<m)out[i]=current(model,v[i],p,l.T,jac+i*8,true);
}
extern "C" __global__ void batch_fit(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out) {
 int s=blockIdx.x*blockDim.x+threadIdx.x;
 if(s<n)out[s]=variant_fit(model,l,seed,s,pct,v,y+size_t(s)*m,m,425);
}
extern "C" __global__ void noise(const double* ideal,double* y,int m,int n,uint64_t seed,double fraction) {
 int k=blockIdx.x*blockDim.x+threadIdx.x;
 if(k<n*m)y[k]=ideal[k%m]+normal(seed+uint64_t(k/m)*0xD1B54A32D192ED03ULL,k%m)*(ideal[k%m]*fraction);
}
#else
extern "C" __declspec(dllexport) void evaluate(int model,const GpuParamLayout* l,const double* v,const double* p,int m,double* out,double* jac) {
 for(int i=0;i<m;++i)out[i]=current(GpuModelType(model),v[i],p,l->T,jac+i*8,true);
}
extern "C" __declspec(dllexport) void batch_fit(int model,const GpuParamLayout* l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out) {
 for(int s=0;s<n;++s)out[s]=variant_fit(GpuModelType(model),*l,seed,s,pct,v,y+size_t(s)*m,m,425);
}
#endif
'''
    return preamble + text + wrappers


def split_source(desc):
    """One model-independent solver fatbin; model and coordinate predicates link in."""
    text = source(desc, outline=False)
    a, b = text.index('HD inline double current('), text.index('HD inline void full(')
    predicates = re.findall(r'HD inline bool (?:conductance|logarithmic)\([^\n]+', text)
    model = text[:a] + text[a:b].replace('HD inline double current(', 'HD double current(')
    variant_enum = re.search(r'enum Variant \{[^}]+\};', text)[0]
    model += variant_enum + '\n' + '\n'.join(p.replace('HD inline', 'HD') for p in predicates) + '\n}\n'
    solver = text[:a] + 'HD double current(GpuModelType,double,const double*,double,double* =nullptr,bool =false);\n' + text[b:]
    for predicate in predicates:
        solver = solver.replace(predicate, predicate[:predicate.index(' {')].replace('HD inline', 'HD')+';')
    return solver, model


def prepare(destination, description_files=()):
    destination = Path(destination); destination.mkdir(parents=True, exist_ok=True)
    names = ['I0_A', 'A', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A']
    models = []
    for path in sorted((ROOT.parent/'cases').glob('*.resolved.json')):
        data = json.loads(path.read_text()); r = data['request']
        free = r['free_to_total']; params = []
        for i, name in enumerate(names):
            j = free.index(i) if i in free else None
            value = r['fixed_values'][i]
            params.append(dict(name=name, free=j is not None, value=value,
                               min=r['min_bounds'][j] if j is not None else value,
                               max=r['max_bounds'][j] if j is not None else value))
        formula = 'I_LW + u/Rsh_ohm'
        if r['model'] in (8, 9): formula += ' + pow(u,alpha)/Rsh2_V_pow_alpha_per_A'
        if r['model'] == 9: formula += ' - Iph_A'
        desc = dict(id=path.name.split('.')[0], T_K=r['T_K'], parameters=params,
                    diode='diode_lw(V, I0_A, A, Rs_ohm, T_K)', current_A=formula,
                    case_file=str(path), model=r['model'])
        models.append(desc)
    custom = json.loads(json.dumps(models[-1]))
    custom['id'] = 'user_second_diode'; custom.pop('case_file')
    for p in custom['parameters']: p.update(free=False, min=p['value'], max=p['value'])
    custom['parameters'][4] = dict(name='A2', free=True, value=2.2, min=1.2, max=4.)
    custom['parameters'].append(dict(name='I02_A', free=True, value=2e-8, min=1e-10, max=1e-6))
    custom['current_A'] += ' + I02_A*exp(u/(A2*kT_V))'
    models.append(custom)
    if description_files:
        models = [json.loads(Path(path).read_text()) for path in description_files]
        if len({d['id'] for d in models}) != len(models):
            raise ModelError('duplicate model ID')
    for desc in models:
        name = desc['id']
        (destination/f'{name}.json').write_text(json.dumps(desc, indent=2)+'\n')
        code = source(desc)
        (destination/f'{name}.cpp').write_text(code)
        (destination/f'{name}.cu').write_text(code)
    (destination/'builtin.cpp').write_text(source(models[0], True))
    (destination/'builtin.cu').write_text(source(models[0], True))
    (destination/'lm_lto.cu').write_text(split_source(models[0])[0])
    (destination/'models.json').write_text(json.dumps(models, indent=2)+'\n')


if __name__ == '__main__':
    import sys
    prepare(sys.argv[1] if len(sys.argv)>1 else ROOT/'build/generated', sys.argv[2:])
