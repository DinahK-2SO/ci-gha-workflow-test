"""Time cl.exe compiling a profile-selected OpenCV translation unit on native Windows x64."""
import argparse
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import sys
import time


SDK = "10.0.26100.0"
SCHEDULE = ("AB", "AA", "BA", "AA", "AA", "AB", "AA", "BA")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def selection(profile, cases):
    source = profile.get("single_translation_unit")
    require(isinstance(source, str) and re.fullmatch(
        r"modules/[a-z][a-z0-9_]*/src/(?:[\w-][\w.-]*/)*[\w-][\w.-]*\.cpp", source, re.ASCII),
        "single_translation_unit must name a modules/<module>/src/*.cpp file.")
    require(isinstance(cases, list) and len(cases) == 2, "Single-file mode needs exactly two source cases.")
    base, candidate = [c["opencv-commit"] for c in cases]
    require(all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (base, candidate)) and base != candidate,
            "Single-file mode needs two different pinned OpenCV commits.")
    require(all(cases[0][key] == cases[1][key] for key in ("ci-gha-repo", "ci-gha-commit")),
            "Use the same pinned CI builder in both source cases.")
    return source, base, candidate


def native_tools():
    require(os.name == "nt" and os.environ.get("PROCESSOR_ARCHITECTURE", "").upper() == "AMD64"
            and not os.environ.get("PROCESSOR_ARCHITEW6432"), "Use native Windows x64 and x64 Python.")
    for key in ("CL", "_CL_", "CFLAGS", "CXXFLAGS", "CC", "CXX"):
        require(not os.environ.get(key), f"Unset ambient tool override {key}.")
    installer = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer"
    vs = subprocess.check_output([installer / "vswhere.exe", "-latest", "-products", "*", "-version",
                                  "[17.0,18.0)", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                  "-property", "installationPath"], text=True).strip()
    require(vs, "VS 2022 native x64 C++ tools were not found.")
    setup = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
    env = dict(os.environ, PATH=str(installer) + os.pathsep + os.environ["PATH"])
    command = f'call "{setup}" {SDK} >nul && set'
    raw = subprocess.check_output(f'"{os.environ["ComSpec"]}" /d /u /c {command}', env=env)
    env = dict((k.upper(), v) for line in raw.decode("utf-16le").splitlines() if "=" in line and not line.startswith("=")
               for k, v in [line.split("=", 1)])
    require(env.get("VSCMD_ARG_HOST_ARCH") == env.get("VSCMD_ARG_TGT_ARCH") == "x64"
            and env.get("WINDOWSSDKVERSION", "").rstrip("\\") == SDK, "Unexpected MSVC environment.")
    tools = Path(vs) / "Common7/IDE/CommonExtensions/Microsoft/CMake"
    return env, tools / "CMake/bin/cmake.exe", tools / "Ninja/ninja.exe"


def windows_args(command):
    shell = ctypes.WinDLL("shell32")
    parse = shell.CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    argv = parse(command, ctypes.byref(count))
    require(argv, "Could not parse CMake's Windows compiler command.")
    try:
        return list(argv[:count.value])
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes, free.restype = [wintypes.HLOCAL], wintypes.HLOCAL
        free(argv)


def idle_build_host():
    lines = subprocess.check_output(["tasklist.exe", "/fo", "csv", "/nh"], text=True, errors="replace")
    names = {r[0].lower() for r in csv.reader(lines.splitlines()) if r}
    busy = names.intersection({"cl.exe", "c1xx.exe", "link.exe", "msbuild.exe", "cmake.exe", "ninja.exe"})
    require(not busy, f"Competing build processes: {sorted(busy)}; preserve this attempt and leave them alone.")


def analyze(rows):
    deltas = {"AB": [], "BA": [], "AA": []}
    for pair, order in enumerate(SCHEDULE, 1):
        x, y = [r for r in rows if r["pair"] == pair]
        require(x["arm"] + y["arm"] == order, f"Wrong pair {pair} order")
        # Positive means A took longer than B; for AA, record second minus first.
        delta = (x["wall_s"] - y["wall_s"]) if order == "AB" else (y["wall_s"] - x["wall_s"])
        deltas[order].append(round(delta, 6))
    savings = deltas["AB"] + deltas["BA"]
    noise = max(map(abs, deltas["AA"]))
    med = statistics.median
    return {"a_minus_b_s_by_order": {k: deltas[k] for k in ("AB", "BA")},
            "aa_second_minus_first_s": deltas["AA"], "median_paired_saving_s": med(savings),
            "largest_observed_aa_gap_s": noise,
            "case_median_s": {a: med(r["wall_s"] for r in rows if r["pair"]
                                     and r["order"] != "AA" and r["arm"] == a) for a in "AB"},
            "passes_screen": all(med(deltas[k]) > 0 for k in ("AB", "BA")) and med(savings) > noise}


def measure(repo, out, profile_path, config_path, check):
    profile_bytes, config_bytes = profile_path.read_bytes(), config_path.read_bytes()
    profile, cases = json.loads(profile_bytes), json.loads(config_bytes)
    tu, base, candidate = selection(profile, cases)
    source = repo / tu

    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", repo, *args],
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"))

    def confirmed_base():
        require(Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() == repo and
                git("rev-parse", "HEAD").decode().strip() == base and not git("status", "--porcelain"),
                f"Use a clean checkout of {base}; the runner will not edit or switch it.")

    confirmed_base()
    require(git("diff", "--no-renames", "--name-only", base, candidate).decode().splitlines() == [tu],
            f"The only changed path must be {tu}.")
    require(not out.is_relative_to(repo), "Choose a fresh output directory outside the OpenCV checkout.")
    env, cmake, ninja = native_tools()
    idle_build_host()
    versions = {a: git("show", f"{rev}:{tu}") for a, rev in (("A", base), ("B", candidate))}
    require(versions["A"] != versions["B"], "The selected source file has identical contents in both commits.")
    require(cmake.is_file() and ninja.is_file() and shutil.which("cl.exe", path=env["PATH"]),
            "The selected Visual Studio installation must provide cl.exe, CMake and Ninja.")
    if check:
        print(f"Single-file preflight passed: {tu}, A={base}, B={candidate}. No build or output directory created.")
        return
    print(f"Single-file compile: {tu}; A={base}, B={candidate}", flush=True)
    out.mkdir(parents=True, exist_ok=False)
    build = out / "build"
    staged = out / source.name
    config = ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}", "-DCMAKE_BUILD_TYPE=Release",
              "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", f"-DBUILD_LIST={tu.split('/')[1]}", "-DCL_Z_OPTION=/Z7",
              "-DBUILD_TESTS=OFF", "-DBUILD_PERF_TESTS=OFF", "-DBUILD_EXAMPLES=OFF", "-DBUILD_JAVA=OFF",
              "-DENABLE_PRECOMPILED_HEADERS=OFF", "-DENABLE_CCACHE=OFF", "-DWITH_IPP=OFF", "-DWITH_ITT=OFF",
              "-DWITH_OPENCL=OFF", "-DWITH_EIGEN=OFF", "-DWITH_ADE=OFF", "-DCPU_DISPATCH=",
              f"-DOPENCV_DOWNLOAD_PATH={out / 'downloads'}"]
    record = {"status": "running", "started": datetime.now().astimezone().isoformat(),
              "base": base, "candidate": candidate, "source": tu, "selected_cases": cases,
              "profile_id": profile["profile_id"], "profile_sha256": hashlib.sha256(profile_bytes).hexdigest(),
              "comparison_sha256": hashlib.sha256(config_bytes).hexdigest(), "runner_sha256": digest(Path(__file__)),
              "source_sha256": {a: hashlib.sha256(src).hexdigest() for a, src in versions.items()},
              "schedule": SCHEDULE, "warmup": "AB", "trials": []}
    receipt = out / "result.json"
    save(receipt, record)
    try:
        with (out / "configure.log").open("wb") as log:
            subprocess.run([cmake, "-S", repo, "-B", build, *config], env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=300)
        db = json.loads((build / "compile_commands.json").read_bytes())
        matches = [r for r in db if Path(r["file"]).resolve() == source.resolve()]
        require(len(matches) == 1, f"Expected exactly one compile command for {tu}, found {len(matches)}.")
        row = matches[0]
        cwd = Path(row["directory"]).resolve()
        argv = windows_args(row["command"])
        compiler = Path(argv[0]).resolve(strict=True)
        selected_cl = shutil.which("cl.exe", path=env["PATH"])
        require(compiler.name.lower() == "cl.exe" and selected_cl and compiler.samefile(selected_cl),
                "Compilation database chose a different compiler.")
        flags = {s[1:].lower() for s in argv if s.startswith(("-", "/"))}
        require({"o2", "c"}.issubset(flags) and not flags.intersection({"zi", "gl"})
                and not any(s.lower().startswith(("/yu", "-yu", "@")) for s in argv),
                "Expected direct optimized /c invocation without shared PDB, PCH, LTCG or response files.")
        source_index, = [i for i, a in enumerate(argv) if a in ("/c", "-c")]
        require(Path(argv[source_index + 1]).resolve() == source.resolve(), "Unexpected /c source argument.")
        argv[source_index + 1] = str(staged)
        # A staged .cpp loses its original directory in the quoted-include search.
        argv.insert(1, f"/I{source.parent}")
        obj_arg, = [a[3:] for a in argv if a.lower().startswith(("-fo", "/fo"))]
        obj = (cwd / obj_arg).resolve()
        require(cwd == build and obj.is_relative_to(build) and obj == (cwd / row["output"]).resolve(),
                "Compiler output must be the configured private object path.")
        obj.parent.mkdir(parents=True, exist_ok=True)
        require(not obj.exists(), f"Unexpected preexisting object: {obj}")
        version_file = Path(env["VCTOOLSINSTALLDIR"]).name
        tracked = [compiler, compiler.with_name("c1xx.dll"), compiler.with_name("c2.dll"),
                   build/"CMakeCache.txt", build/"compile_commands.json", build/"cvconfig.h"]
        tracked.extend(p for p in (source.with_name("precomp.hpp"), source.with_suffix(".hpp")) if p.is_file())
        frozen = {p.name: digest(p) for p in tracked}
        record.update(host_target="x64/x64", windows=sys.getwindowsversion().build, sdk=SDK,
                      msvc_toolset=version_file, input_sha256=frozen)
        save(out / "command.json", {"directory": str(cwd), "cmake_arguments": config,
                                    "original_command": row["command"], "measured_argv": argv})
        record["command_receipt_sha256"] = digest(out / "command.json")
        for pair, order in enumerate(("AB",) + SCHEDULE):
            for slot, arm in enumerate(order, 1):
                idle_build_host()
                staged.write_bytes(versions[arm])
                obj.unlink(missing_ok=True)
                with (out / f"{pair:02}-{slot}-{arm}.log").open("wb") as log:
                    start = time.perf_counter_ns()
                    result = subprocess.run(argv, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=120)
                    wall = (time.perf_counter_ns() - start) / 1e9
                result.check_returncode()
                with obj.open("rb") as f:
                    head = f.read(8)
                machine, = struct.unpack_from("<H", head, 6 if head[:4] == b"\0\0\xff\xff" else 0)
                require(machine == 0x8664 and obj.stat().st_size > 20, "Expected a new native x64 COFF object.")
                record["trials"].append({"pair": pair, "order": order, "slot": slot, "arm": arm, "wall_s": wall,
                                         "object_bytes": obj.stat().st_size})
                save(receipt, record)
                print(f"{'warmup' if pair == 0 else f'pair {pair}'} {order} slot {slot} {arm}: {wall:.3f} s", flush=True)
        confirmed_base()
        require(frozen == {p.name: digest(p) for p in tracked}, "A frozen tool or generated configuration changed.")
        record["summary"] = analyze(record["trials"])
        record["status"] = "passed"
        print(json.dumps(record["summary"], indent=2))
    except Exception as exc:
        record.update(status="failed", error=str(exc))
        raise
    finally:
        record["finished"] = datetime.now().astimezone().isoformat()
        save(receipt, record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True, help="Selected source workload profile.")
    parser.add_argument("--config", type=Path, required=True, help="Effective two-case comparison JSON.")
    parser.add_argument("--check", action="store_true", help="Check inputs and tools without compiling or creating outputs.")
    parser.add_argument("--repo", type=Path, required=True, help="Clean OpenCV checkout at the pinned base, with both commits locally available.")
    parser.add_argument("--out", type=Path, required=True, help="New local study directory; never reused.")
    args = parser.parse_args()
    measure(args.repo.resolve(), args.out.resolve(), args.profile.resolve(), args.config.resolve(), args.check)
