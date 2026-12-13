# Native MSVC overlap of same-name OpenCV source files

Copy **this entire folder**. It uses no HOBL, lab connection, ETW driver or
machine-wide settings. Supply Windows PowerShell 7.2+, Python 3.9+, Git,
native Visual Studio 2022 C++ tools/SDK, and a **disposable** generated
OpenCV world build tree. Do not point it at someone else's or an active build:
the script cleans **the world project**. It never writes to the source checkout.
Use the same architecture/toolset, build directory and source paths for all
arms. Only x64 has been exercised here; native ARM64 is a separate gate.

Use OpenCV [`8b5e515`](https://github.com/opencv/opencv/commit/8b5e51541d6ae89aa8a122558d86cec67301eeca)
unmodified, VS generator, shared world with core, imgproc, calib, geometry
and videoio included (normal full module list), CMake 4.x and its selected
dependency cache. Configure once, before measurement. For native x64:

```powershell
$cfg = @('-G','Visual Studio 17 2022','-A','x64',"-DCMAKE_GENERATOR_INSTANCE=$vs",
  '-DBUILD_opencv_world=ON','-DBUILD_EXAMPLES=OFF','-DBUILD_opencv_apps=ON',
  '-DBUILD_TESTS=OFF','-DBUILD_PERF_TESTS=OFF','-DBUILD_DOCS=OFF','-DBUILD_JAVA=OFF',
  '-DBUILD_opencv_python3=OFF','-DWITH_IPP=OFF','-DWITH_ITT=OFF','-DWITH_OPENCL=OFF',
  '-DWITH_FFMPEG=OFF','-DWITH_ADE=OFF','-DWITH_EIGEN=OFF','-DWITH_OPENEXR=OFF',
  '-DWITH_MSMF=OFF','-DWITH_KLEIDICV=OFF','-DWITH_ORBBEC=OFF','-DWITH_GSTREAMER=OFF',
  '-DWITH_OPENGL=OFF','-DCPU_BASELINE=SSE2','-DCPU_DISPATCH=')
& $cmake -S $src -B $build @cfg
if ($LASTEXITCODE) { throw 'configure failed' }
```

Set `$msbuild` and `$python` to the actual installed executable paths.
Set `$work` to an existing local directory outside the package, build and source.
Each output directory must be new. For example, from the copied folder:

```powershell
$dirs = @()
foreach ($arm in 'off','shared4','shared1','shared4','off') {
    $out = Join-Path $work "$($dirs.Count)-$arm"
    .\Run.ps1 -BuildDirectory $build -MSBuild $msbuild -Python $python -Mode $arm -OutputDirectory $out
    $dirs += $out
}
.\Compare.ps1 -Runs $dirs
```

Each invocation selects the eight real entries in `inputs.txt` inside the
generated world project. They include same-stem sources and sources with extra
definitions. The captured metadata is not used to rewrite object names or
defines. All modes use the native compile prerequisites and the same project
limit; only the shared scheduler properties and compiler budget change.
`off` is the generated default. `shared1` and `shared4` use MultiProcCL, a shared
compiler budget of one or four, enforcement across builds, and CL server mode.
This is one project: a peak in its eight phases does **not** establish compliance
with a machine-wide process limit, utilization or a full-build speedup.

`/Bt+` records a source path, counter endpoints and duration for each actual
frontend/backend invocation. The analyzer checks the machine's counter
frequency, matches full relative paths, ignores log emission order, and counts
only reported phase intervals, excluding the gap between a source's phases.
`phases.json` includes pair intersections and times relative to the first phase.
It fails on missing/ambiguous clocks rather than substituting task elapsed time.
`outputs.json` maps each tracked source's real `/Fo` to a distinct new object,
checks its scoped macros, and hashes the entire COFF object with **only** the
four-byte header timestamp zeroed. `Compare.ps1` rejects any command or object
difference. For this subset it also requires serial off/one-slot controls and
at least one overlapping same-stem pair with peak two to four in each four-slot
arm. Equal command hashes require running all arms at the same paths.

Optionally pass `-TestMissingObject` to one arm: after a successful clean build,
the probe removes **one of its own newly measured objects** for the nested
`parallel.cpp`, reruns without cleaning and requires exactly that source to
recompile, all outputs to match, and the other seven object bytes not to change.
The compiler phase format and build-target names are toolset-specific; keep
failed attempts separate. Use `python -B -m unittest test_analyze` in the
package for the parser controls. Keep the output directory (including full
native logs and command trackers) in approved storage.
