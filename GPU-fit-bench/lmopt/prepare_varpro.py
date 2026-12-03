"""Correct only inner QR rank scaling; keep the measured LM/guard binary immutable."""
from pathlib import Path
import hashlib
HERE=Path(__file__).resolve().parent
source=(HERE/'bench.cpp').read_text()
old='for(int j=0;j<n;++j){\n   for(int pass=0;pass<2;++pass)'
assert source.count(old)==1
source=source.replace(old,'for(int j=0;j<n;++j){\n   double originalNorm=0;for(int i=0;i<m;++i)originalNorm=std::hypot(originalNorm,q[i*n+j]);\n   for(int pass=0;pass<2;++pass)')
old='if(!(norm>largest*1e-13))'
assert source.count(old)==1
source=source.replace(old,'if(!(norm>originalNorm*1e-13))')
target=HERE/'build/varpro.cpp'
target.write_text('// Generated from bench.cpp SHA256 '+hashlib.sha256((HERE/'bench.cpp').read_bytes()).hexdigest()+'; column-relative QR rank.\n'+source)
(HERE/'build/varpro-objects').mkdir(exist_ok=True)
