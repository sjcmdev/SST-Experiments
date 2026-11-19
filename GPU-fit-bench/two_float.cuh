#pragma once
// Two-float arithmetic; no FP64 arithmetic in the operators or transcendental functions.
struct FF {
    float hi=0, lo=0;
    __host__ __device__ FF() = default;
    __host__ __device__ FF(double x):hi(float(x)),lo(float(x-double(hi))) {}
    __host__ __device__ FF(float h,float l):hi(h),lo(l) {}
    __host__ __device__ operator double() const { return double(hi)+double(lo); }
};
__device__ FF operator+(FF a,FF b) {
    float s=a.hi+b.hi;
    if (!isfinite(s)) return FF(s,0);
    float v=s-a.hi, e=(a.hi-(s-v))+(b.hi-v)+a.lo+b.lo;
    float h=s+e; return FF(h,e-(h-s));
}
__device__ FF operator-(FF a) { return FF(-a.hi,-a.lo); }
__device__ FF operator-(FF a,FF b) { return a+(-b); }
__device__ FF operator*(FF a,FF b) {
    float p=a.hi*b.hi;
    if (!isfinite(p)) return FF(p,0);
    float e=fmaf(a.hi,b.hi,-p)+a.hi*b.lo+a.lo*b.hi+a.lo*b.lo;
    float h=p+e; return FF(h,e-(h-p));
}
__device__ FF operator/(FF a,FF b) {
    float q=a.hi/b.hi;
    if (!isfinite(q)) return FF(q,0);
    FF r=a-b*FF(q,0); return FF(q,0)+FF((r.hi+r.lo)/b.hi,0);
}
#define MIXED(OP) \
__device__ FF operator OP(FF a,double b){return a OP FF(b);} \
__device__ FF operator OP(double a,FF b){return FF(a) OP b;}
MIXED(+) MIXED(-) MIXED(*) MIXED(/)
#undef MIXED
__device__ FF& operator+=(FF& a,FF b){ a=a+b; return a; }
__device__ FF& operator/=(FF& a,FF b){ a=a/b; return a; }
__device__ bool operator<(FF a,FF b){return a.hi<b.hi || (a.hi==b.hi && a.lo<b.lo);}
__device__ bool operator>(FF a,FF b){return b<a;}
__device__ bool operator<=(FF a,FF b){return !(a>b);}
__device__ bool operator>=(FF a,FF b){return !(a<b);}
__device__ bool operator==(FF a,FF b){return a.hi==b.hi && a.lo==b.lo;}
__device__ bool operator!=(FF a,FF b){return !(a==b);}
__device__ bool isfinite(FF a){return isfinite(a.hi);}
__device__ bool isnan(FF a){return isnan(a.hi);}
__device__ FF fabs(FF a){return a<FF(0)?-a:a;}
__device__ FF fmin(FF a,FF b){return a<b?a:b;}
__device__ FF fmax(FF a,FF b){return a>b?a:b;}
__device__ FF sqrt(FF a){ FF s(sqrtf(a.hi),0); return s+(a-s*s)/(FF(2)*s); }
__device__ FF exp(FF x){
    if(x.hi>88) return FF(INFINITY,0);
    if(x.hi<-103) return FF(0,0);
    const FF ln2(0.6931471805599453094);
    int k=int(rintf(x.hi*1.4426950408889634f));
    FF r=x-FF(k)*ln2, t(1), sum(1);
    for(int i=1;i<=14;++i){t=t*r/FF(i);sum+=t;}
    return FF(ldexpf(sum.hi,k),ldexpf(sum.lo,k));
}
__device__ FF log(FF x){
    if(!(x>FF(0))) return FF(x==FF(0)?-INFINITY:NAN,0);
    FF y(logf(x.hi),0);
    for(int i=0;i<2;++i) y+=(x-exp(y))/exp(y);
    return y;
}
__device__ FF pow(FF x,FF y){return exp(y*log(x));}
__device__ double shuffle(double x,int o){return __shfl_down_sync(0xffffffff,x,o);}
__device__ float shuffle(float x,int o){return __shfl_down_sync(0xffffffff,x,o);}
__device__ FF shuffle(FF x,int o){return FF(shuffle(x.hi,o),shuffle(x.lo,o));}
__device__ double broadcast(double x){return __shfl_sync(0xffffffff,x,0);}
__device__ float broadcast(float x){return __shfl_sync(0xffffffff,x,0);}
__device__ FF broadcast(FF x){return FF(broadcast(x.hi),broadcast(x.lo));}
#define CMP(OP) \
__device__ bool operator OP(FF a,double b){return a OP FF(b);} \
__device__ bool operator OP(double a,FF b){return FF(a) OP b;}
CMP(<) CMP(>) CMP(<=) CMP(>=) CMP(==) CMP(!=)
#undef CMP

__device__ FF& operator-=(FF& a,FF b){a=a-b;return a;}
