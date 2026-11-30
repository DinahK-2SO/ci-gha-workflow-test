# OpenCV Windows build comparison

Copy this **entire folder** to run the full OpenCV build comparison. It includes
the scripts, configurations, dependency lock and source manifest. Run the
commands below from inside the copy; no parent checkout or sibling test
package is needed. On a fresh machine, missing sources and dependencies
still require network access.

## 1. Select the comparison

The checked-in `comparison.json` is ready to run for [opencv/ci-gha-workflow#359](https://github.com/opencv/ci-gha-workflow/pull/359).
Both cases build the same OpenCV 5.x commit (`c261e6e`); only the CI action
changes, from the PR's merge base (`26e5e97`) to its pinned head (`a83c7a6`).
No edits are needed for this comparison.

For a different comparison, edit `comparison.json`. Each object is one
independent test with six source values:

```json
[
  {
    "label": "my-test",
    "opencv-repo": "<owner>/<opencv-repository>",
    "opencv-branch": "<branch>",
    "opencv-commit": "<full lowercase 40-character SHA>",
    "ci-gha-repo": "<owner>/<ci-workflow-repository>",
    "ci-gha-branch": "<branch>",
    "ci-gha-commit": "<full lowercase 40-character SHA>"
  }
]
```

Add/remove objects as needed (1-8 tests, in list order). `label` is optional;
if provided, keep it unique. Each test builds its selected OpenCV commit using
its selected CI action. Branches record provenance; commits select the code.

Select a workload with `-ProfilePath`, relative to the **`opencv-build` folder**
even when you launch the script from another directory. Each source profile
names its case list in `comparison_file` (also package-relative). An explicit
`-ConfigPath` overrides only the case list.

| Source profile | Default comparison | C++ checks per build |
|---|---|---:|
| `profile.json` (default) | Same OpenCV source, baseline vs. PR CI action | 11 |
| [`profile-ippe.json`](profile-ippe.json) | [DinahK-2SO/opencv#1](https://github.com/DinahK-2SO/opencv/pull/1): `c261e6e` vs. `2b3bcd5`, both built with CI `26e5e97` | 13 |

```powershell
.\Run-Comparison.ps1 -ProfilePath .\profile-ippe.json -WorkParent C:\ocv -RepoIntegrityChecks
```

In the profile, edit `smoke_cases` to select exact GoogleTest names. Each
group lists its `projects` in preference order (geometry on 5.x, calib3d on
4.x) and the `tests` to run in that executable. Both cases must run every
selected check. The default adds `Calib3d_SolvePnP.generic` to the original
ten checks; the IPPE profile also includes `Calib3d_SolvePnP.accuracy_planar`
and `Calib3d_SolvePnP.accuracy_planar_tag`. These checks run after build timing.

The selected profile controls the workload for every case. It disables CMake's
optional Java and JNI discovery in the test's fresh build trees so that a
host JDK does not add Java wrappers to the reference build. No JDK, `JAVA_HOME`
or system setting is changed; keep the reference workload checks enabled.
`minimum_free_memory_gib` (16 GiB in this profile) sets the free-RAM gate
for preparation and for each native build. Set it in the chosen source profile for an approved
functional run with a different budget. It is a start threshold, not a memory
cap. Keep both cases on the same profile; do not edit an old run's protocol.

## 2. Run

On Windows, install PowerShell 7, Git/Git Bash and the matching native C++
tools/SDK (Visual Studio 2019 on x64, 2022 on ARM64). Pass `-WorkParent` with a short,
writable local path outside the checkout, such as `C:\ocv`. Longer paths can
push generated MSBuild intermediate file names past the 259-character limit,
stopping the run before compilation.

```powershell
.\Run-Comparison.ps1 -WorkParent C:\ocv -Check -RepoIntegrityChecks:$true
.\Run-Comparison.ps1 -WorkParent C:\ocv
```

The first command is an optional read-only preflight; only the second starts
the comparison.

Dependencies and Git repositories are cached across runs; Python wheels respect local pip sources.
Each test gets its own checkouts and build tree. `/nr:false` is test-only.

By default, trusted-input mode skips repeated input integrity checks, assuming
the source/package/cache files are not edited outside normal Git cache updates.
`RepoIntegrityChecks` defaults to false. Use
`.\Run-Comparison.ps1 -WorkParent C:\ocv -RepoIntegrityChecks:$true` to enable full checking.
New dependency downloads, source/architecture identity checks and all build-result
validation remain checked. Copies and manifest/evidence hashing are not skipped.

### Time a single source file on Windows x64

For the [IPPE row-pointer experiment](https://github.com/DinahK-2SO/opencv/pull/1),
pass `-SingleFileRepo` to the same launcher from the **source `opencv-build`
folder** (or its complete copy). It selects `single_translation_unit` from
the profile (`modules/geometry/src/ippe.cpp` here). The two entries in the
profile's `comparison_file`, or an explicit `-ConfigPath`, supply A and B.
They must pin different OpenCV commits that differ only in that file, and
the same CI builder. Without `-SingleFileRepo`, the launcher still runs full
builds and the selected correctness checks.

```powershell
.\Run-Comparison.ps1 -ProfilePath profile-ippe.json -SingleFileRepo C:\ado\opencv-fork -WorkParent C:\ocv -Check
.\Run-Comparison.ps1 -ProfilePath profile-ippe.json -SingleFileRepo C:\ado\opencv-fork -WorkParent C:\ocv
```

Use an idle **native x64 development machine** with x64 Python 3.9+ on PATH
as `python`, Git, VS 2022 native x64 C++ tools, its bundled CMake/Ninja and
Windows SDK `10.0.26100.0`. Supply a clean, local OpenCV checkout at A with
both source revisions available. Fetch the candidate branch beforehand if
needed. The launcher leaves the checkout in place; no lab run or research
checkout is required. `-Check` checks the inputs and tools without compiling.

The source-only workload uses its own reduced Release configuration: CMake
and Ninja export the module's actual MSVC `/O2` compile command with
precompiled headers disabled. Both versions use one staged source path and
a freshly generated object each time. The stopwatch covers `cl.exe /c`
from launch to exit, including object emission. It excludes configuration,
linking and the full-profile tests. The selected CI action is not executed.

One excluded `AB` warm-up is followed by `AB / AA / BA / AA / AA / AB / AA / BA`.
`AA` recompiles the same baseline to estimate timing noise. Positive `A - B`
favors the candidate. A screen passes only when both order medians favor B
and the overall median paired saving exceeds the largest observed absolute
`AA` gap. This is a screening rule, not a significance test.

Each invocation creates a new `single-tu-<id>` under `-WorkParent` (or the
usual per-user work parent). `result.json` includes the source selections,
measurement order, warm-ups, trial times and decision; `command.json` and
the logs preserve the compile command and diagnostics. See the [original
development-machine measurements](https://github.com/DinahK-2SO/opencv-win-furnish/tree/b4f016e0011272ca224a58998ab011ad24fd5b0f/src/results/2026-1130/ippe-msvc-x64).

## 3. Read the results

The command prints the run directory under the specified `-WorkParent`
(for example, `C:\ocv\run-<id>`).
`summary.json` records progress/errors; `results\functional-summary.json`
contains verified results after all tests pass, shaped like this
(placeholders, not measurements):

```json
{
  "status": "configured_comparison_passed",
  "conditions": [
    {
      "label": "<test label>",
      "status": "functional_build_passed",
      "native_wall_seconds": "<build seconds>",
      "selected_cpp_checks_passed": "<check count>"
    }
  ]
}
```

Per-test logs and receipts are in `results\<ordinal>-<label>\export`.
Timings are diagnostic, not proof of a speedup. See `COMPARISON.md` for limits
and optional settings.
