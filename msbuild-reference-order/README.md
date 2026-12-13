# MSBuild project-reference order probe

Copy this entire folder. In native Windows PowerShell 7.2+, run, for example:

```powershell
.\Run.ps1 -VSRoot 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools' -CMake cmake -OutputDirectory C:\temp\reference-run-01
```

Requires native VS 2022 C++ tools, a Windows SDK, .NET Framework 4.x with its
C# compiler and CMake 3.20+ with the Visual Studio generator. For another VS
major supply its matching generator. Use `-Architecture ARM64` on native ARM64.
No OpenCV, HOBL, network or package download is required. The output path must
not exist. Each of the three configurations starts with no objects or DLL;
each builds the same DLL and runs an executable that checks its return value.

* **stock**: a single executable project both compiles the consumer and links the producer.
* **pass-option**: the same graph with only MSBuild's
  `AllowParallelCompileInReferencedProjects=true` added to the invocation.
* **split-object**: CMake gives the consumer compilation a separate OBJECT
  target. The executable still links the producer normally, and the compiler
  still depends on the real build-generated API header.

A two-second pre-link marker on the DLL in **all** arms makes overlap observable;
this fixture measures **event order**, never production wall-time gains. The
runner uses the generated ALL_BUILD project and the same four-slot settings
per arm. In `summary.json` negative compile offsets mean compilation began or
ended before the DLL link task finished. Consumer linking must still follow
the producer link, and the executed consumer must return its expected value.
A pass-option build need not exhibit overlap; that is an experimental outcome.

The per-arm `events.tsv` contains UTC ticks and project/target/task contexts;
`native.binlog` supports local replay with the corresponding MSBuild toolset.
Keep raw build logs and machine paths in approved storage. An MSBuild project
start, reference-target span, or compiler task start is **not** an OS worker
admission timestamp. The probe does not modify any existing project or SDK.

## Optional real-source discriminator

For a separate **fresh, disposable, already configured** native Visual Studio
OpenCV 5.x tree at `8b5e51541d6ae89aa8a122558d86cec67301eeca`, enable shared
world and examples and supply that build directory. This optional step needs the
external OpenCV sources, configure-time tools and any selected dependency cache.
It does not fetch or configure them. For example:

```powershell
 .\Test-GeneratedSamples.ps1 -BuildDirectory C:\work\fresh-cv -MSBuild 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\amd64\MSBuild.exe' -OutputDirectory C:\work\sample-evidence
```

The check confirms both generated projects reference world, runs **only** their
`ClCompile` targets, then requires two new objects and no world DLL/import
library. It creates intermediate outputs in the disposable tree and keeps the
logs and hashes in the fresh evidence directory. `BuildProjectReferences=false`
is for this compile-only discriminator, **not** a proposed build configuration.

## Optional complete OpenCV two-sample pilot (native Windows x64)

Use the **same unmodified OpenCV checkout** at `8b5e51541d6ae89aa8a122558d86cec67301eeca`
and two fresh build trees. Only the candidate gets `TwoSamplePilot.cmake` as a
`CMAKE_PROJECT_INCLUDE`; the input is never patched. All generated projects
and executables remain enabled. The external CMake hook changes the ownership
of the two detector compilation units in the candidate only. It is an experiment,
not an upstream patch. Use a short local path outside Windows TEMP, a VS 2022
C++ x64 toolchain/SDK, a CMake 4.x executable supporting the VS 2022 generator
and the cache/network prerequisites for the selected OpenCV configuration.
The probe does not change toolchain installation or power settings.

Example setup from the copied package (PowerShell 7.2+, with `$src`, `$work`,
`$vs`, `$cmake` and `$msbuild` set to the absolute paths for your machine):

```powershell
$opts = @('-G','Visual Studio 17 2022','-A','x64',"-DCMAKE_GENERATOR_INSTANCE=$vs",
  '-DBUILD_opencv_world=ON','-DBUILD_EXAMPLES=ON','-DBUILD_opencv_apps=ON',
  '-DBUILD_TESTS=OFF','-DBUILD_PERF_TESTS=OFF','-DBUILD_JAVA=OFF','-DBUILD_DOCS=OFF',
  '-DBUILD_opencv_python3=OFF','-DWITH_IPP=OFF','-DWITH_ITT=OFF','-DWITH_OPENCL=OFF',
  '-DWITH_FFMPEG=OFF','-DWITH_ADE=OFF','-DWITH_EIGEN=OFF','-DWITH_OPENEXR=OFF',
  '-DWITH_MSMF=OFF','-DWITH_KLEIDICV=OFF','-DWITH_ORBBEC=OFF','-DWITH_GSTREAMER=OFF',
  '-DWITH_OPENGL=OFF','-DCPU_BASELINE=SSE2','-DCPU_DISPATCH=','-DOPENCV_DOWNLOAD_TRIES_LIST=1')
$A = Join-Path $work A; $B = Join-Path $work B
$hook = (Resolve-Path .\TwoSamplePilot.cmake).Path.Replace('\','/')
& $cmake -S $src -B $A @opts
if ($LASTEXITCODE) { throw 'Baseline configure failed' }
& $cmake -S $src -B $B @opts "-DCMAKE_PROJECT_INCLUDE=$hook"
if ($LASTEXITCODE) { throw 'Candidate configure failed' }
.\Test-PilotGraph.ps1 -Baseline $A -Candidate $B
```

Run the following separately on A and B, sequentially, using a distinct fresh
output directory every time. **The build tree is cleaned on purpose**; never
use a shared or in-progress build tree. `-Jobs` must be the same throughout.

```powershell
.\Measure-PilotBuild.ps1 -BuildDirectory $A -OutputDirectory "$work\diag-A" -CMake $cmake -MSBuild $msbuild -Jobs 8 -Diagnostic
.\Measure-PilotBuild.ps1 -BuildDirectory $B -OutputDirectory "$work\diag-B" -CMake $cmake -MSBuild $msbuild -Jobs 8 -Diagnostic
```

Check `receipt.json` and `events.tsv`: compilation should finish earlier relative
to the world link in the candidate, but executable links must remain after it.
Do not score an incomplete build or an arm without its required products. For
timing, omit `-Diagnostic`; use both orders and a consecutive unchanged pair
(A,B,A,A,B,A), with the same host, concurrency and workload. The timer charges
the serial CMake `ZERO_CHECK` and the complete native Release `ALL_BUILD`.
Cleaning, installation and running the version utility and both samples with
`--help` are outside the clock. The runner compares built/installed sample
inventories to the pinned project's rules; successful help checks establish
loading/argument processing, not equivalence of detector outputs. Do not equate
a changed event position or a shorter post-link tail with a full-build saving.

## Isolate the private world PCH (native Windows x64)

Use a separate, clean checkout of fork commit [`fed20f6`](https://github.com/DinahK-2SO/opencv/commit/fed20f60e9b4953834ae35f9bf98325401c4d01b)
for **both** arms. Use the complete two-sample example's VS 2022 configure
options and prerequisites above, but **do not use `TwoSamplePilot.cmake`**.
Add `-DENABLE_PRECOMPILED_HEADERS=ON` to both. On A only, pass
`-DCMAKE_PROJECT_INCLUDE=<absolute forward-slash path to WorldPchOff.cmake>`.
B takes the normal published source behavior. The off control changes only
the world target's `DISABLE_PRECOMPILE_HEADERS` property, not the global option.
The source checkout must contain the same Unicode and importer code throughout.
Use separate, disposable build trees; do not time the configure step.

```powershell
.\Test-WorldPchGraph.ps1 -Off $A -On $B
# Use identical native tools, job budget and a new output directory for each run.
.\Measure-PilotBuild.ps1 -BuildDirectory $A -OutputDirectory "$work\warm-A" -CMake $cmake -MSBuild $msbuild -Jobs 8 -WorldPch Off
.\Measure-PilotBuild.ps1 -BuildDirectory $B -OutputDirectory "$work\warm-B" -CMake $cmake -MSBuild $msbuild -Jobs 8 -WorldPch On
```

Exclude both warmups; run A,B,A,A,B,A for scoring. The runner rejects residual
world PCH files after clean and verifies create/use switches in real Release
compiler tracking and a new, nonempty PCH in B only. Counts are tracking-file
command rows, not process counts. Keep wall times, host data and binary logs
in approved storage. Require both A-minus-B contrasts to exceed the unchanged
A/A absolute difference before attributing a clean-build improvement.

For a fixed-client check use the [axis-0 L2 ONNX fixture at opencv_extra `422c7cb`](https://github.com/opencv/opencv_extra/blob/422c7cb050448843e8975d2bb1c7f6300ead46f7/testdata/dnn/onnx/conformance/node/test_l2normalization_axis_0/model.onnx).
In a native VS developer PowerShell compile against the first install, then reuse
the identical executable. Do not place a world DLL beside it. The client checks
the actual DLL path, all pixels of a lossless PNG round trip with a known
geometric transform, and every element of the normalized tensor.

```powershell
.\Test-WorldProduct.ps1 -Install "$work\warm-A\install" -Model $onnx -Client "$work\world-check.exe" -Compile
.\Test-WorldProduct.ps1 -Install "$work\warm-B\install" -Model $onnx -Client "$work\world-check.exe"
```
