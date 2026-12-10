# Native Windows MSVC translation-unit A/B fixtures (x64 and ARM64)

**Measurement scope:** the December 9-10 local optimization results were measured
on **native Windows x64**. Native ARM64 is a separate execution target, not a
performance conclusion. Run both arms on the same host; never use an x64 result
as an ARM64 baseline.

Copy **this entire `msvc-tu-repro` folder** to a local disk. Each selector prepares an independent A/B; none uses HOBL, a notes checkout or a sibling test package. The test compares two representations of selected work from [OpenCV 5.x at `8b5e515`](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca). It does not time the complete OpenCV file or build.

| `-Case` | Baseline vs. candidate | Correctness boundary |
|---|---|---|
| `unicode` | `std::pair` entries vs. two-field aggregates, with identical range literals, headers and `std::initializer_list`. | The reader writes every ordered field including the sentinel, then the base flag for every code point. It does not test the separate case/whitespace maps. |
| `unicode-maps` | The three remaining uint32-pair tables vs. plain records for the exact same literals and map boundaries. | Writes ordered lowercase, uppercase and spacing-range entries, then checks lowercase and spacing membership for every code point. The source oracle does not call either compiled binary-search implementation. |
| `unicode-constant-backing` | Same `std::pair` type, public `extern const` list, private backing list, literals and reader on both arms. Only the backing qualifier changes from `const` to `constexpr`. | Uses the same independent ordered-field and expanded-code-point oracle as `unicode`. This separates required constant evaluation from a change of row type or the addition of a private backing list. |
| `onnx` | Chained literal registrations vs. a descriptor table and one insertion loop in `ONNXImporter2`. | Same case-sensitive `std::map`, aliases, overwrite order and invoked handler for every key. Only the literal prefix of the AI domain is reduced; the dynamic simple-layer loop is outside the fixture. |
| `broadcast` | Collapse dimensions and byte strides inside each typed functor instantiation vs. sharing the same pinned statements in a non-template helper. | Every coordinate's two input offsets and output offset are compared with the original uncollapsed layouts, including contiguous, zero-stride, padded and singleton cases. A typed scalar probe keeps distinct instantiations; it is not the full numeric kernel. |
| `tflite` | Literal `TFLiteImporter` registrations vs. a descriptor table and loop. | Retains the different handler signature, static table, early return and by-value result. The reader invokes the key-to-handler mapping on two calls. A stub reports handler identity; it does not parse a model. |
| `resize-block` | A copy of the pinned nearest-neighbor BLOCK plane loop per depth vs. a shared byte-stride loop with a typed crop-fill callback. | The ordinary branch copies full pixels. Both crop branches store an already converted fill of the correct type. Tests cover seven dispatched depths, repeated nearest indices, row/column fill and multiple batches/channel blocks. Binary16 and bfloat16 have distinct two-byte payloads. |

## Prepare without a compiler

Use PowerShell 7.2+, Git and a local OpenCV checkout containing the pinned commit and the five source blobs. A partial Git clone can fetch missing objects: cache them before disconnecting. No download or tool installation is performed by the package itself. Use **new** work directories outside the package and checkout, in approved internal storage.

```powershell
.\Prepare-Case.ps1 -Case onnx -OpenCvRepository C:\ado\opencv -OutputDirectory C:\work\onnx-input-01
.\Test-DispatchPreparation.ps1 -PreparedDirectory C:\work\onnx-input-01
```

Preparation uses `git show`, not a checkout or preprocessor. It writes `A`/`B` source and checker files, `expected.bin` and `manifest.json` with the source pin, blob ID and SHA-256 hashes. The `prepared-only` stage certifies no compilation or timing. Unicode fields use little-endian bytes without struct padding. Dispatch chains are recorded from right to left within each assignment statement. The broadcast oracle enumerates uncollapsed geometry independently of the C++ transformation. Generated OpenCV portions retain the provenance of the pinned [OpenCV source and license](https://github.com/opencv/opencv/blob/8b5e51541d6ae89aa8a122558d86cec67301eeca/LICENSE); do not commit generated work directories.

For `resize-block`, run `.\Test-ResizePreparation.ps1 -PreparedDirectory <newly prepared directory>` to check the oracle by a second, whole-pixel traversal. The half-format carriers hold exact preconverted bits; the reduced worker does not measure `saturate_cast`, map construction or parallel scheduling. A product change must retain those operations, qualify crop and ordinary runtime separately, and pass the real blocked-nearest output checks. A bilinear-only edge test does not qualify nearest-neighbor behavior.

## Measure on a build-authorized machine

Use an idle native Windows x64/x64 or ARM64/ARM64 MSVC developer environment with the C++ toolset and Windows SDK on `PATH`, `INCLUDE` and `LIB`. Use ARM64 to qualify an ARM64 hypothesis. Do not mix host/target architectures, compare different toolsets as if they were repeats, or run this on a shared busy machine.

On Windows ARM64, install the **native ARM64 MSVC C++ tools** and Windows SDK.
For the VS 2022 investigation, start in an interactive **Command Prompt** and
initialize the native developer environment (use the corresponding `x64`
arguments and native component on an x64 machine):

```bat
for /f "usebackq delims=" %i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -version "[17.0,18.0)" -requires Microsoft.VisualStudio.Component.VC.Tools.ARM64 -property installationPath`) do set "NATIVE_VS=%i"
call "%NATIVE_VS%\Common7\Tools\VsDevCmd.bat" -no_logo -host_arch=arm64 -arch=arm64
pwsh -NoProfile
```

In that PowerShell, from the copied package, check every case before timing:

```powershell
.\Test-NativeSmoke.ps1 -ExpectedArchitecture arm64 -OpenCvRepository C:\ado\opencv -WorkDirectory C:\work\arm64-smoke-01
```

The smoke check is untimed. It compiles, links and runs both variants, verifies
the machine type of every executable and compares the output to the pinned
oracle. It writes `smoke.json` in the new work directory. All timing entry
points derive the native architecture from Windows and reject cross-host or
cross-target MSVC tools. The PCH batch additionally requires an existing
Visual Studio build configured for that same platform (e.g. `-A ARM64`).
The standalone fixtures add the archived MSVC NEON define only on ARM64.

```powershell
.\Run-Comparison.ps1 -PreparedDirectory C:\work\onnx-input-01 -ResultsDirectory C:\work\onnx-result-01
```

The runner checks all input hashes. It compiles each reader outside the timed interval, checks both warmups, then alternates ABBA/BAAB blocks in fresh object directories. The clock covers compiler process launch through exit for `case.cpp`. Linking, running the produced reader and comparing its output hash are untimed; all measured objects must pass. `run.json` records the toolset, flags, hashes, architecture and completion status. Only a complete run has a usable `trials.csv`; inspect both order directions and baseline variation. Compiler logs, binaries and timing data stay internal.

A shorter isolated compile is a lead only. Confirm functionality and runtime in the real target, compare the pinned unmodified product with the exact proposed commit, then check a clean uninstrumented native MSBuild build before describing a product win.

### Real world-target PCH batch

The optional `full-tu\Measure-WorldPchBatch.ps1` uses an external **clean, pinned
OpenCV checkout and its completed native Visual Studio Release world build**
with exactly one CMake-generated C++ PCH helper. It works from the copied
`msvc-tu-repro` folder; it does not depend on a notes checkout. From the same
native developer environment used to build that library:

```powershell
.\full-tu\Measure-WorldPchBatch.ps1 -SourceDirectory C:\ocv\source -BuildDirectory C:\ocv\build -ExpectedCommit fed20f60e9b4953834ae35f9bf98325401c4d01b -ResultsDirectory C:\ocv\new-pch-batch
```

The eight sources span core, imgproc, features, DNN, photo and stitching.
Both arms use their recorded product commands and include locations. A removes
only the generated PCH switches; B first compiles the helper into a fresh PCH,
then builds the same sources. B's reported compiler time includes creating it.
Each invocation writes to a new object path, keeps floating-point flags, and
rejects PCH mismatch warnings. Compare the scored AB, AA and BA pairs after
the excluded warmups; keep `run.json`, `trials.csv` and logs internally.

For an **untimed ARM64 compilation check**, use a clean checkout of
[the PCH product candidate](https://github.com/DinahK-2SO/opencv/commit/fed20f60e9b4953834ae35f9bf98325401c4d01b)
and a short, fresh local work path. The following command generates a native
Release world project, captures the compiler records for the eight real TUs
and replays them both ways. It checks the ARM64 COFF machine field of each
object, including the PCH creator. This checks compatibility, not a full
world build, product linkage, PowerLab qualification or a speedup.

```powershell
.\full-tu\Test-WorldPchSmoke.ps1 -ExpectedArchitecture arm64 -OpenCvRepository C:\ocv\source -WorkDirectory C:\ocv\pch-arm64-smoke
```

`full-tu\world-pch-consumer.cpp` links to the real world library. Pass a model
path for the native ONNX engine, a TFLite model path and a new binary output
path. It writes deterministic resized image pixels and loaded layer names,
checks the EXR round trip and camera registry, and prints the elapsed time for
the repeated image operations. Compare the output bytes in separate processes
with matching DLLs; an isolated batch is not evidence for the entire build.

To check actual DNN inference as well, pass three additional arguments: an ONNX
L2-normalization model for axis 0, the fully connected TFLite input (two
little-endian float32s), and its reference output (three float32s). For this
mode the second model argument must be `fully_connected.tflite`. Use the
pinned `opencv_extra` test data for the comparison. With NumPy available, the
two tensors can be exported from `testdata/dnn/tflite` using
`numpy.load(path, allow_pickle=False).astype("<f4").tofile(output)` on
`fully_connected_inp.npy` and `fully_connected_out_Identity.npy`. The probe
checks shapes, finite values and numerical error separately from the image clock.

To check a real product Unicode object separately from the reduced case, compile
`full-tu\unicode-product-check.cpp` with that checkout's private tokenizer header,
link it with the matching native `unicode-data.obj` and Release runtime, and run
it with a new binary output path. Compare its SHA-256 with the prepared Unicode
`expected.bin` only after verifying that the entries at the product pin match the
fixture pin. The reader exercises the real object, not another definition of the
table. It is not a substitute for the linked tokenizer tests.

Use the analogous `full-tu\unicode-product-maps-check.cpp` reader with the
`unicode-maps` oracle for the additional case/spacing tables. Include the
matching real `unicode.cpp` consumer in compile and linked functional checks:
its lowercase and spacing-mark binary-search predicates name the row type.

The optional product runtime probe, `full-tu\importer-runtime-check.cpp`, links
against the matching native DNN/core libraries and headers. Pass four arguments:
`onnx` or `tflite`, a pinned model path, a fresh layer-name output file, and
the number of measured loads (1-10000). It reads the model into memory once,
selects the OpenCV CPU engine, discards one warmup, and prints the sum of the
loader-call durations in nanoseconds. Compare layer-name output bytes across
products; time both orders with unchanged-baseline controls. This isolates
importer setup, not disk I/O or inference. Run real inference/reference tests
separately. Use matching DLLs (including the DNN runtime DLL) in each process.

**Validation scope (2026-12-09):** all six selectors have been built, linked and run against their independent output oracles with native Windows x64 MSVC 19.52, in both order directions. The table and importer selectors exercise the representation or registration change only. The broadcast and resize selectors do not substitute for full numerical-kernel, runtime or ARM64 qualification. Timing receipts are kept outside this repository.

**ARM64 portability (2026-12-10):** on [native Windows ARM64 CI](https://github.com/DinahK-2SO/ci-gha-workflow-test/actions/runs/48448447391),
both variants of all six standalone cases compiled, linked and matched their
expected output. No time comparison was taken. The aligned full-build result
reported on December 10 remains **x64 only**.

## Installed tokenizer correctness

For an **installed-product** correctness check, copy this whole `msvc-tu-repro`
folder and run `.\full-tu\Test-InstalledTokenizer.ps1` from a native x64 or
ARM64 VS developer shell with PowerShell 7.2+, Git, the C++ toolset and SDK.
Supply `-InstalledHeaders` (installed `include` directory), `-ImportLibrary`,
one or more `-ProductDll` paths with that same world-library name,
`-ExtraRepository` and a new private `-WorkDirectory`. The matching installed
product must expose the public `cv::dnn::Tokenizer` API. The checker verifies
which DLL the client actually imported on every run. Use a clean
[opencv_extra input revision](https://github.com/opencv/opencv_extra/tree/66eaaea4855a5c4bfa9365c650d0470ba542a6da/testdata/dnn/llm):
cache the GPT-2 and uncased BERT model directories locally before disconnecting.
The test uses the published GPT-2 reference token IDs and well-formed BERT
case, accent and whitespace inputs whose expected words map to pinned
vocabulary IDs. It checks normalized decoded text on the BERT cases. No
HOBL, downloads, timing or changes to the installed product are required.
`run.json` records the product identities and check receipts.

## Warm DLL load quality control

For a separate **runtime** quality screen of two already-built, trusted
native `unicode-data.cpp` objects with the same public table types, use
`.\full-tu\Measure-UnicodeLoadWindow.ps1 -OpenCvRepository C:\src\opencv -StockObject C:\work\a.obj -CandidateObject C:\work\b.obj -WorkDirectory C:\work\load-01`.
Copy the whole `msvc-tu-repro` folder. Use a native x64 or ARM64 VS developer
shell with the matching C++ runtime, Windows SDK, Git, PowerShell 7.2+, and a
clean matching OpenCV header checkout containing the pinned fixture inputs.
No downloads are required with those Git objects cached. The test links two
private DLLs, copies the stock DLL for an unchanged control, and checks all
three against a digest derived from both independent source oracles. It times
**warm DLL load through CRT initialization**, excluding digest calculation
and unload. Paths and order are controlled; this is neither a cold process
launch nor OpenCV inference or a whole-product guarantee. Keep `windows.csv`
and `run.json` private; do not run timed trials in public CI.
`-SmokeOnly` loads, checks and unloads each of the three locally built DLLs
once, without a clock or a timing CSV.
For a narrower private measurement, `-CrtWindow` adds the same test-only
library-initialization marker to both DLLs. The driver verifies its placement
before the producer's startup entries using the link maps. `crt_ticks` runs
from that marker to user `DllMain` process attach; it includes all remaining
initializers in this small DLL, not just the changed tables. It excludes most
loader work and must fit inside the simultaneously recorded load window.
Repeat with object roles reversed and inspect both unchanged-copy contrasts.

## Static-initialization form controls

Copy the entire `msvc-tu-repro` folder. From PowerShell 7.2+ in a native
x64 or ARM64 VS developer shell, run
`.\static-init\Test-InitializerForms.ps1 -WorkDirectory C:\scratch\init-forms`.
This synthetic test requires only the native C++ toolset and Windows SDK:
no OpenCV checkout, downloads, HOBL, or lab job. Optionally select table
lengths with `-RowCounts 1,32,256`. The work directory must be new.

The producer and reader compile separately. The reader checks every field
and the number/order of observable runtime calls. `forms.json` distinguishes
accepted programs and required-constant-initialization diagnostics, and
counts COFF startup relocations in the producer, not in the CRT or reader.
An array with a runtime call must be rejected when constant initialization
is mandatory. A registered startup routine by itself says nothing about
how expensive it is or whether it fills the elements. This is not a timing
benchmark; keep receipts local.

## Native libpng architecture check

Copy this whole **msvc-tu-repro** folder. In a native Windows x64 or ARM64 VS
developer shell, run `.\full-tu\Test-PngNative.ps1 -OpenCvRepository C:\src\opencv -WorkDirectory C:\scratch\png-native`
with PowerShell 7.2+, Git, CMake, the Windows SDK and VS 2022/2026 C++ tools.
Provide a clean local OpenCV checkout at **8b5e51541d6ae89aa8a122558d86cec67301eeca**;
allow OpenCV's normal configure-time downloads or supply its populated download cache.
The new work directory keeps configuration/build logs and release objects. The
test builds the real libpng project and verifies that the three ARM inputs emit
their NEON functions on ARM64 and are absent on x64. A shared reader function
is a positive control on either architecture. No benchmark or lab job is run.

## Separate full-TU input: rotary embedding

[`full-tu/rotary-direct-intrinsics.patch`](full-tu/rotary-direct-intrinsics.patch) changes one include in `modules/dnn/src/layers/rotary_embedding_layer.cpp`: use the core SIMD interface directly instead of including the private GEMM header that also brings it in. Keep `softmax.hpp`, `shape_utils.hpp` and all scalar/SIMD code unchanged. This is a patch input for the **real** TU, not a standalone case. Relative includes, generated OpenCV headers and target flags must come from an actual matching configured build. Do not time a relocated source or substitute the IPPE profile's pins/options. Compare the same source location in two disposable checkouts of the pinned baseline, verify the scalar and SIMD rotary outputs, and qualify any result on the actual product revision.
