# Clang-cl world-style PCH comparison

Copy **only this folder**. Use Windows, a matching developer environment and SDK, a Windows MSVC-ABI clang-cl, CMake 3.20+, Ninja and Python 3.8+. No model, source checkout, package download, network access or HOBL is needed. The compiler and its environment select the architecture. Native timing requires both the compiler process image and the target executable to match the OS; `--check-only` allows a runnable emulated target and emits no timed trials.

```powershell
python .\run.py --output C:\results\new-world-pch-case
```

Choose a **new** local result directory outside this folder. Use `--compiler`, `--cmake` and `--ninja` for tool paths if needed. The two Release trees differ only by a target-private C++ PCH. The same STL prefix appears in the source of every worker; a C source, an explicitly opted-out C++ source and the separate client must not inherit it.

The runner requests all worker objects together at a fixed job budget (default four). The default is eight workers; for a scale comparison, set `--workers` to an independently established consumer count **before** timing. It removes only the named objects and generated PCH outputs in its own new trees. Each B trial pays for creation; A has no PCH. It checks Ninja's actual action log and equal non-PCH commands, then links and executes the same reference checks outside the clock. After warmups it rotates AB/AA/BA three times. Both ordered median benefits must exceed the maximum absolute unchanged AA difference. `result.json` and per-trial logs remain in the output directory. This is a paid synthetic batch, not a clean OpenCV build.

## Bundled-header reduction

For a separate **bundled HarfBuzz header reduction**, add `--harfbuzz $opencv` to the small-case command. Use the clean `3rdparty/harfbuzz` subtree from [OpenCV 8b5e515](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca/3rdparty/harfbuzz), cached locally. This mode derives the count from the pinned translation units whose first significant line includes `hb.hh`. It compiles small independent consumers of that real header using the bundled feature definitions and target options. It charges the PCH creator, checks the worker direction/tag interface and keeps C, opted-out C++ and the client outside the PCH. Other first includes are not silently selected. This is neither a real shaping test nor a measurement of the vendored library's actual source files. The default STL case is unchanged.

The valid workers declare their functions before defining them. A separate, untimed compile-only control checks that the header's required missing-prototype diagnostic still fires identically with and without the PCH. The test does not turn off that warning. The independent [public FontFace check](text-check/README.md) exercises the installed shaping and raster path.

## Paid real-source cohort

`real_group.py` is a separate, native-only diagnostic for Windows Ninja/clang-cl. It configures two **new** build trees from the same clean OpenCV Git revision; do not point it at someone else's build outputs. Supply a trusted local manifest with `pin` (full commit) and `included` (unique `source` and SHA-256 `sha256` for every selected C++ file in one directory). Fix the entire list before running. An optional `signature` constrains the normalized non-output compiler flags. The definitions file is a JSON array of your approved CMake `-D...` arguments, including Release, export of compile commands, the exact compiler and Ninja paths, and your world build/dependency options. Cache required third-party inputs ahead of offline runs. An existing approved OpenCV project include is chained, not discarded.

```powershell
python .\real_group.py --source $opencv --manifest $manifest --definitions $definitions --output $newTree
```

Only selected world C++ actions may gain the private PCH; every other original compile command must match. In newly created trees the tool prepares dependencies, then rebuilds all listed objects together with a fresh creator and PCH for B. It records exact Ninja actions, native object identities, clocks and AB/BA/AA decisions in `result.json`. This does not link a library, check end-user behavior or time a clean default target. Do those separately for a passing cohort.

For the distinct **complete bundled static target**, first generate a manifest with `python .\harfbuzz_prefix.py --source $opencv --build $stockBuild --output $manifest`, then add `--target libharfbuzz` to the `real_group.py` command above. All original vendor source commands must match the pinned first-header population and one flag family. Only the selected sources acquire `hb.hh`; other source files still compile in every batch. Each arm requests the actual static archive. B pays for the creator object and the PCH side output, and both arms verify the vendor's compiler diagnostic. All unrelated commands, including an existing world-target PCH, must remain unchanged. The tool uses a private install prefix in each new tree when the definitions set one. Use the independent text checker for linked product qualification; even a complete library rebuild is not the complete OpenCV default target.

With either real target, `--check-only` performs the two fresh graph/object checks and omits the measured pairs. Real-target mode requires a native compiler and native objects even for this control.

After a passing real bundled archive, `python .\prefix_order.py --source $opencv --paid $newTree --manifest $manifest --output $newOrderResults` checks a separate question: whether placing the private prefix first changes compiler-emitted text or diagnostics for *any* of the original sources. It uses each stock command in preprocessing mode, repeats the unchanged input, and probes the exact header and the actual generated CMake wrapper separately. The compiler minimizes whitespace; controls require that changed string literals and packing pragmas remain distinguishable. A mismatch or unstable repeat is recorded, not normalized away. Even exact text is not a new binary or performance result.

To compare a clean, direct **bundled-library product commit** with its parent, run the real static-target command in a new directory and add `--product-source $child --order-evidence $newOrderResults\result.json`. Both build from their own unmodified CMake files. This mode requires a build-files-only child and matching textual/diagnostic evidence for every original member. Every original compile command outside the one private prefix must match, including the unrelated world PCH. The timer includes all library objects and the archive; qualify the opt-out configuration and the linked renderer separately.

Run `python .\vendor_modes.py --source $child --manifest $manifest --definitions $definitions --output $newModes` for the separate configuration controls. It configures one new tree and checks the private creator and users with a per-file definition, an explicitly skipped source, the user/global/builtin opt-outs, Debug and restored Release. It does not time the configurations or compile a library.

**Separate protobuf diagnostic:** with a built stock Ninja/clang-cl OpenCV tree at the same bundled protobuf source revision as the linked baseline, run `python .\protobuf_order.py --source $opencv --build $stockBuild --output $newResults`. It discovers the largest original flag family and checks only its actual consumers of the guarded `stubs/stringpiece.h`. Every other original library member is listed as a control. The original, unchanged repeat and forced-header compiler text and diagnostics are compared per file. The paired `port_def.inc` / `port_undef.inc` scope markers are never used as standalone prefixes. This screen does not benchmark or modify protobuf.

For a separate **target-wide product proposal**, use `python .\product_graph.py --a $stockBuild --b $candidateBuild --expect on --output $newJson` on two configured Ninja trees made with the same clang-cl. The audit verifies the intended ordinary C++ world population against the single largest stock flag family. All other original commands must match, and each eligible consumer must use the same generated creator and private header. Use `--expect off` for an explicit opt-out. The audit is read-only except for its new JSON output; it does not compile, clean, time or validate a DLL.

An out-of-tree CMake target can embed the drive and full source path in its object filename. The audit normalizes that spelling only when it encodes the exact compiled source below the same target directory and the compiler's output flag names that very object. It never pairs targets or source units by basename.

## Product qualification

The source baseline for this case is [OpenCV 5.x at `8b5e515`](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca). A product implementation can use the existing `ENABLE_PRECOMPILED_HEADERS` option for ordinary `opencv_world` C++ sources under Ninja and the clang-cl frontend. Sources with individual flags, definitions or include settings retain their original commands. Do not inject a DNN module header into other modules, change the CPU target, or carry the PCH into C sources or separate targets.

To check the product rather than the fixture, compare a direct child with its unchanged parent, verify enabled, reconfigured and disabled graphs, then build the complete configured default target. Charge fresh PCH creation, keep clean and installation outside the build timer, and verify both installed libraries with the same public consumers. A smaller source batch and an emulated target are not substitutes for that native clean-build comparison.
