# Native MSVC translation-unit A/B fixtures

Copy **this entire `msvc-tu-repro` folder** to a local disk. Each selector prepares an independent A/B; none uses HOBL, a notes checkout or a sibling test package. The test compares two representations of selected work from [OpenCV 5.x at `8b5e515`](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca). It does not time the complete OpenCV file or build.

| `-Case` | Baseline vs. candidate | Correctness boundary |
|---|---|---|
| `unicode` | `std::pair` entries vs. two-field aggregates, with identical range literals, headers and `std::initializer_list`. | The reader writes every ordered field including the sentinel, then the base flag for every code point. It does not test the separate case/whitespace maps. |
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

```powershell
.\Run-Comparison.ps1 -PreparedDirectory C:\work\onnx-input-01 -ResultsDirectory C:\work\onnx-result-01
```

The runner checks all input hashes. It compiles each reader outside the timed interval, checks both warmups, then alternates ABBA/BAAB blocks in fresh object directories. The clock covers compiler process launch through exit for `case.cpp`. Linking, running the produced reader and comparing its output hash are untimed; all measured objects must pass. `run.json` records the toolset, flags, hashes, architecture and completion status. Only a complete run has a usable `trials.csv`; inspect both order directions and baseline variation. Compiler logs, binaries and timing data stay internal.

A shorter isolated compile is a lead only. Confirm functionality and runtime in the real target, compare the pinned unmodified product with the exact proposed commit, then check a clean uninstrumented native MSBuild build before describing a product win.

**Validation scope (2026-12-09):** all five selectors have been built, linked and run against their independent output oracles with native Windows x64 MSVC 19.52, in both order directions. The table and importer selectors exercise the representation or registration change only. The broadcast and resize selectors do not substitute for full numerical-kernel, runtime or ARM64 qualification. Timing receipts are kept outside this repository.

## Separate full-TU input: rotary embedding

[`full-tu/rotary-direct-intrinsics.patch`](full-tu/rotary-direct-intrinsics.patch) changes one include in `modules/dnn/src/layers/rotary_embedding_layer.cpp`: use the core SIMD interface directly instead of including the private GEMM header that also brings it in. Keep `softmax.hpp`, `shape_utils.hpp` and all scalar/SIMD code unchanged. This is a patch input for the **real** TU, not a standalone case. Relative includes, generated OpenCV headers and target flags must come from an actual matching configured build. Do not time a relocated source or substitute the IPPE profile's pins/options. Compare the same source location in two disposable checkouts of the pinned baseline, verify the scalar and SIMD rotary outputs, and qualify any result on the actual product revision.
