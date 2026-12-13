# Descriptor cross-check correctness probe

Copy **this whole folder** to a local disk. The entry point is the CMake executable
`descriptor-crosscheck THREADS ROUNDS`. It needs a C++17 compiler, CMake 3.16+
and an already installed native **shared Release OpenCV 4.10.0** SDK (core or
world, with CMake config, headers, import library and DLL). No HOBL, checkout,
network, downloaded model or runtime cache is needed. Use a matching architecture
and a clean build directory. Never place an unrelated DLL alongside the executable.

Example from a native Visual Studio developer PowerShell with a matching Ninja on PATH:

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DOpenCV_DIR=$env:OpenCV_DIR"
if ($LASTEXITCODE) { throw 'configure failed' }
cmake --build build
if ($LASTEXITCODE) { throw 'build failed' }
# Set OpenCVBin to the directory containing the intended shared Release DLL.
$env:PATH = "$env:OpenCVBin;$env:PATH"
.\build\descriptor-crosscheck.exe 20 10 *> probe.log
if ($LASTEXITCODE) { Get-Content probe.log -Tail 8; throw 'probe failed' }
```

[Upstream fixture at 4.10.0](https://github.com/opencv/opencv/blob/71d3237a093b60a27601c20e9ee6c3e52154e8b1/modules/features2d/perf/perf_batchDistance.cpp#L132-L167):
300 query rows, 500 columns and four perturbed training copies per query. The two
cases here are byte Hamming and float L2 with mutual nearest-neighbor checking.
Seed 809564 is reset for each case. The probe compares input bytes generated
with one and the requested thread setting. A scalar exhaustive search then picks
the first minimum in each direction and checks every training row's source.
Under that checked condition every query has a mutual match. The probe compares
**all indices and distances** in mutual, forward and reverse calls; it does not
assume all possible inputs must have a match. Odd/even rounds swap the thread
order. A thread setting is not a measurement of actual CPU placement.

Keep `probe.log` on approved storage; it contains the loaded Windows DLL path,
input fingerprints (noncryptographic), extrema, round/setting and first bad row
on failure. Preserve the executable and DLL SHA-256, native architecture, OpenCV
build configuration and thread backend separately. For a toolchain comparison,
keep the executable fixed and run fresh processes, changing only the compatible
DLL directory; verify the **printed loaded path** in every arm. This is a
correctness control, not the upstream perf harness or an operator timing test.
