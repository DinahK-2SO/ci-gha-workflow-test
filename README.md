# OpenCV Windows test packages

Each folder is a separate test package. Copy the complete folder for the
test you want; none needs the other packages or the repository root.

| Test | What to copy | Run from inside the copy (PowerShell 7) |
|---|---|---|
| Build and check full OpenCV revisions | [`opencv-build`](opencv-build/README.md) | `.\Run-Comparison.ps1 -WorkParent C:\ocv` |
| Time a single OpenCV `.cpp` with native x64 MSVC | [`opencv-build`](opencv-build/README.md#time-a-single-source-file-on-windows-x64) | `.\Run-Comparison.ps1 -ProfilePath profile-ippe.json -SingleFileRepo C:\ado\opencv-fork` |
| Compile and time the standalone DLS fill | [`dls-repro`](dls-repro/README.md) | `.\Run-DlsComparison.ps1` |
| Compare warmed DLS runtimes across Windows and WSL toolchains | [`dls-repro`](dls-repro/matrix/README.md) | `.\Run-RuntimeMatrix.ps1` |
| Prepare a source-derived MSVC A/B fixture, then measure it on a build-authorized machine | [`msvc-tu-repro`](msvc-tu-repro/README.md) | `.\Prepare-Case.ps1 -Case onnx -OpenCvRepository C:\ado\opencv -OutputDirectory C:\work\onnx-input-01` |

The full-build launcher and `comparison.json` used to be at the repository
root. They now live in `opencv-build`; update any saved command or custom
config path accordingly. See each package's README for prerequisites.
