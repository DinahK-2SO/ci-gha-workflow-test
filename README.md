# OpenCV Windows test packages

Each folder is a separate test package. Copy the complete folder for the
test you want; none needs the other folders or the repository root.

| Test | What to copy | Run from inside the copy (PowerShell 7) |
|---|---|---|
| Build and check full OpenCV revisions | [`opencv-build`](opencv-build/README.md) | `.\Run-Comparison.ps1 -WorkParent C:\ocv` |
| Time a single OpenCV `.cpp` with native x64 MSVC | [`opencv-build`](opencv-build/README.md#time-a-single-source-file-on-windows-x64) | `.\Run-Comparison.ps1 -ProfilePath profile-ippe.json -SingleFileRepo C:\ado\opencv-fork` |
| Compile and time the standalone DLS fill | [`dls-repro`](dls-repro/README.md) | `.\Run-DlsComparison.ps1` |
| Compare a private standard-library PCH with Windows clang-cl | [`llvm-world-pch`](llvm-world-pch/README.md) | `python .\run.py --output C:\results\new-world-pch-case` |
| Link actual pose tutorial helper objects and verify deterministic results without a GUI | [`tutorial-pnp-object-check`](tutorial-pnp-object-check/README.md) | Configure with the six matched objects, then run `pnp_object_check.exe` on the pinned cube |
| Compare warmed DLS runtimes across Windows and WSL toolchains | [`dls-repro`](dls-repro/matrix/README.md) | `.\Run-RuntimeMatrix.ps1` |
| Check descriptor outputs at two thread settings | [`descriptor-crosscheck`](descriptor-crosscheck/README.md) | Build with CMake, then `.\build\descriptor-crosscheck.exe 20 10` |
| Observe native project-reference build order | [`msbuild-reference-order`](msbuild-reference-order/README.md) | `.\Run.ps1 -VSRoot <VS installation> -OutputDirectory <fresh path>` |
| Check native compile overlap and same-name objects | [`msbuild-collision-overlap`](msbuild-collision-overlap/README.md) | Run `Run.ps1` on a disposable pinned world build; compare with `Compare.ps1` |

The full-build launcher and `comparison.json` used to be at the repository
root. They now live in `opencv-build`; update any saved command or custom
config path accordingly. See each package's README for prerequisites.
