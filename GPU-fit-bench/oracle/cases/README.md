Fixtures v1, SI units. `grid.jsonl` has stable case IDs, `GpuModelType` names,
`voltage_V`, and named parameters. `Rsh2` has units V^alpha/A, not ohms unless
alpha=1. Values are binary64 inputs; the oracle imports their exact binary values
into mpmath at 50 decimal digits. The thermal constant is the exact binary64
constant shared by JFM; this separates algorithm error from constant rounding.

`derivatives.json` contains IFT and independent central finite differences for
every parameter, including temperature, for both the implemented equation and
the full physical equation. Inactive parameter derivatives are zero. Derivatives
are in A per unit of the named parameter. Samples use positive junction voltages,
where differentiation with respect to alpha is real and smooth.

`baseline/` records this job's observations, metrics and SHA-256 source hashes.
`null` current with a typed reference error means no real value; a null CPU/GPU
current means NaN/Inf. Expected references are decimal strings, never rounded to
double. Physical roots list the upper-junction-voltage branch first. The second
entry, when present, is the other real branch of an even-power shunt.

Coverage: 5 mV dense voltage grid at 100, 300 and 400 K; Cartesian endpoints
of all active requested bounds; 32 deterministic log-distributed parameter sets
per model; exponential overflow/underflow; W arguments near 1.38 and 236 and up
to 1e10000; adjacent binary64 voltages around current sign changes; sub-1e-30 A
currents. Seed: 20261118. Not an exhaustive Cartesian dense voltage/parameter
grid. The actual JFM UI bounds are wider than the requested I0/n/Rs/Rsh window;
alpha (0.1..10), Rsh2 (1e-6..1e15), Iph (0..1e6) cover the UI endpoints.
