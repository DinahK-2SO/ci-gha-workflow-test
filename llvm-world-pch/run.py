"""Pay for fresh CMake PCH creation and all selected worker objects in each Ninja trial."""

import argparse
from collections import Counter
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import time


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def machine(path):
    with path.open("rb") as f:
        header = f.read(64)
        if len(header) != 64 or not header.startswith(b"MZ"):
            raise ValueError(f"Not a PE image: {path}")
        f.seek(struct.unpack_from("<I", header, 60)[0])
        signature, code = struct.unpack("<4sH", f.read(6))
        if signature != b"PE\0\0":
            raise ValueError(f"Not a PE image: {path}")
        return code


def os_machine():
    current, native = wintypes.WORD(), wintypes.WORD()
    query = ctypes.WinDLL("kernel32", use_last_error=True).IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
    if not query(wintypes.HANDLE(-1), ctypes.byref(current), ctypes.byref(native)):
        raise ctypes.WinError(ctypes.get_last_error())
    return native.value


def argv(entry):
    if "arguments" in entry:
        return entry["arguments"]
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    n = ctypes.c_int()
    args = split(entry["command"], ctypes.byref(n))
    if not args:
        raise ctypes.WinError()
    try:
        return list(args[:n.value])
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(args)


def without_prefix(args):
    result, uses, i = [], [], 0
    while i < len(args):
        if (args[i:i+2] in (["-Xclang", "-include-pch"], ["-Xclang", "-include"])
                and args[i+2:i+3] == ["-Xclang"] and i + 3 < len(args)
                and Path(args[i+3]).name.startswith("cmake_pch.")):
            uses.extend(args[i:i+4])
            i += 4
        elif (args[i][:3].lower() in ("/yu", "-yu", "/fi", "-fi", "/fp", "-fp")
              and Path(args[i][3:]).name.startswith("cmake_pch.")):
            uses.append(args[i])
            i += 1
        else:
            result.append(args[i])
            i += 1
    return result, uses


def log_rows(log):
    with log.open("rb") as f:
        rows = [line.decode("utf-8").rstrip("\r\n").split("\t") for line in f if not line.startswith(b"#")]
    if any(len(row) < 5 for row in rows):
        raise ValueError("Incomplete Ninja action row")
    return rows


def check_vendor_diagnostic(entry, folder, arm):
    source = (Path(entry["directory"]) / entry["file"]).resolve(strict=True)
    probe = folder / (arm+"-prototype-control.cpp")
    probe.write_text('#include "hb.hh"\nint check_proto_policy(int x) { return x; }\n', encoding="ascii")
    cmd = []
    replaced = 0
    for v in argv(entry):
        if v.replace("\\", "/").casefold() == source.as_posix().casefold():
            v = str(probe)
            replaced += 1
        elif v.startswith(("/Fo", "-Fo")):
            v = "/Fo"+str(probe.with_suffix(".obj"))
        elif v.startswith(("/Fd", "-Fd")):
            v = "/Fd"+str(probe.with_suffix(".pdb"))
        cmd.append(v)
    if replaced != 1:
        raise ValueError("Missing or repeated source in the vendor diagnostic control")
    log = folder / (arm+"-prototype-control.log")
    with log.open("w", encoding="utf-8") as f:
        proc = subprocess.run(cmd, cwd=entry["directory"], stdout=f, stderr=subprocess.STDOUT)
    data = log.read_text(encoding="utf-8", errors="replace")
    if (proc.returncode == 0 or probe.with_suffix(".obj").exists() or
            not any("error:" in line and "check_proto_policy" in line and "-Wmissing-prototypes" in line
                    for line in data.splitlines())):
        raise ValueError(f"{arm}: the pinned header's prototype diagnostic was not retained; see {log}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", default=os.environ.get("CXX") or "clang-cl")
    p.add_argument("--cmake", default="cmake")
    p.add_argument("--ninja", default="ninja")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--workers", type=int, help="consumer count selected before timing; default eight for the STL case")
    p.add_argument("--harfbuzz", type=Path, help="separate bundled-header case using this clean pinned OpenCV checkout")
    p.add_argument("--blocks", type=int, default=3)
    p.add_argument("--check-only", action="store_true", help="functional and graph controls, no timings")
    a = p.parse_args()
    vendor = None
    if a.harfbuzz:
        from harfbuzz_prefix import population
        vendor = population(a.harfbuzz)
        count = len(vendor["included"])
        if a.workers is not None and a.workers != count:
            p.error("Use the complete preselected first-hb.hh population, not a timing-selected count.")
        a.workers = count
    elif a.workers is None:
        a.workers = 8
    cc, cm, nj = (shutil.which(v) for v in (a.compiler, a.cmake, a.ninja))
    if (os.name != "nt" or not all((cc, cm, nj)) or not 1 <= a.blocks <= 20 or not 1 <= a.jobs <= 8
            or not 1 <= a.workers <= 256):
        p.error("Use a Windows developer shell with clang-cl, CMake, Ninja, 1..256 workers, 1..8 jobs and 1..20 blocks.")
    if any(os.getenv(v) for v in ("CL", "_CL_", "LINK", "_LINK_", "CFLAGS", "CXXFLAGS")):
        p.error("Remove ambient compiler/linker flag overrides for this comparison.")
    version = subprocess.check_output([cc, "--version"], text=True).strip()
    if "clang version" not in version or "windows-msvc" not in version:
        p.error("Select a clang-cl toolchain targeting the Windows MSVC ABI.")
    native = os_machine()
    if not a.check_only and machine(Path(cc)) != native:
        p.error("Non-native compiler: use --check-only.")
    src, out = Path(__file__).resolve().parent, a.output.resolve()
    if src == out or src in out.parents or (a.harfbuzz and (out == a.harfbuzz.resolve() or a.harfbuzz.resolve() in out.parents)):
        p.error("Use a new output directory outside this package.")
    out.mkdir(parents=True, exist_ok=False)
    print(f"Output: {out}", flush=True)

    def invoke(cmd, log, cwd):
        with log.open("w", encoding="utf-8") as f:
            start = time.perf_counter_ns()
            code = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode
            elapsed = (time.perf_counter_ns() - start) / 1e9
        if code:
            raise RuntimeError(f"Exit {code}; see {log}")
        return elapsed

    workers = {f"worker_{n}.cpp" for n in range(1, a.workers + 1)}
    original = workers | {"check.cpp", "bypass.cpp", "c_control.c"}
    receipt = {"status": "incomplete", "native_os": native, "compiler_machine": machine(Path(cc)),
               "compiler": cc, "version": version, "jobs": a.jobs, "check_only": a.check_only,
               "source_sha256": {f.name: sha(f) for f in sorted(src.iterdir()) if f.is_file()},
               "workers": a.workers, "harfbuzz": vendor,
               "clock": "wall time of one Ninja request for all workers, including PCH creation",
               "arms": {}, "trials": [], "pairs": []}

    def save():
        (out / "result.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

    save()
    controls = {}
    for arm in "AB":
        b = out / arm
        cmd = [cm, "-S", str(src), "-B", str(b), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
               "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DCMAKE_C_COMPILER:FILEPATH=" + cc,
               "-DCMAKE_CXX_COMPILER:FILEPATH=" + cc, "-DCMAKE_MAKE_PROGRAM:FILEPATH=" + nj,
               "-DUSE_WORLD_PCH=" + ("ON" if arm == "B" else "OFF"), f"-DWORKER_COUNT={a.workers}"]
        if vendor:
            cmd.append("-DHB_SOURCE_DIR:PATH="+str(a.harfbuzz.resolve()/"3rdparty/harfbuzz/src"))
        invoke(cmd, out / f"{arm}-configure.log", out)
        invoke([nj, "-C", str(b), f"-j{a.jobs}", "world_check"], out / f"{arm}-build.log", out)
        exe = b / "world_check.exe"
        if not a.check_only and machine(exe) != native:
            raise ValueError("Non-native target: use --check-only.")
        invoke([str(exe)], out / f"{arm}-check.log", b)
        db = json.loads((b / "compile_commands.json").read_text(encoding="utf-8-sig"))
        commands, targets, creators, hashes = {}, [], [], {}
        pch_files = set()
        for e in db:
            file = (Path(e["directory"]) / e["file"]).resolve(strict=True)
            name = file.name
            obj = (Path(e["directory"]) / e["output"]).resolve(strict=True).relative_to(b).as_posix()
            if name.startswith("cmake_pch."):
                creators.append(obj)
                files = [v[3:] for v in argv(e) if v[:3].lower() in ("/fp", "-fp")
                         and Path(v[3:]).suffix.lower() == ".pch"]
                if Path(obj).suffix.lower() in (".pch", ".gch"):
                    files.append(obj)
                for f in files:
                    pch_files.add((Path(e["directory"]) / f).resolve(strict=True).relative_to(b).as_posix())
                continue
            if name not in original or name in commands:
                raise ValueError(f"Unexpected or duplicate translation unit: {file}")
            args, uses = without_prefix(argv(e))
            if bool(uses) != (arm == "B" and name in workers):
                raise ValueError(f"Unexpected PCH use by {file}: {uses}")
            if any("cmake_pch." in arg for arg in args):
                raise ValueError(f"Unmatched PCH flags for {file}")
            commands[name] = [re.sub(re.escape(b.as_posix()), "<build>", v.replace("\\", "/"), flags=re.I)
                              for v in args]
            hashes[name] = sha(file)
            if name in workers:
                targets.append(obj)
        if set(commands) != original or len(creators) != int(arm == "B"):
            raise ValueError("Wrong producer/consumer population")
        if vendor and arm == "B":
            wrapper = (b/"CMakeFiles/world_workers.dir/cmake_pch.hxx").read_text(encoding="utf-8-sig")
            header = (a.harfbuzz.resolve()/"3rdparty/harfbuzz/src/hb.hh").as_posix()
            if header.casefold() not in wrapper.replace("\\", "/").casefold() or "stl.hpp" in wrapper:
                raise ValueError("Wrong private vendor PCH input")
        if vendor:
            probe_entry, = [e for e in db if Path(e["file"]).name == "worker_1.cpp"]
            check_vendor_diagnostic(probe_entry, out, arm)
        rows = [v for v in log_rows(b / ".ninja_log") if Path(v[3]).name.startswith("cmake_pch.")]
        logged = {v[3].replace("\\", "/") for v in rows}
        if (len(pch_files) != int(arm == "B") or not set(creators) <= logged <= set(creators) | pch_files
                or len({(v[0], v[1], v[4]) for v in rows}) != int(arm == "B")
                or not all(Path(f).name.startswith("cmake_pch.") for f in pch_files)):
            raise ValueError("Did not find precisely the expected PCH creation action")
        # With clang-cl /Yc, Ninja can log the creator object, not its /Fp side output.
        outputs = sorted(logged | pch_files)
        for obj in targets + outputs:
            target = (b / obj).resolve(strict=True)
            target.relative_to(b)
            if target.suffix.lower() not in (".obj", ".pch", ".gch"):
                raise ValueError(f"Refusing a non-object/PCH output: {target}")
        controls[arm] = commands, hashes
        receipt["arms"][arm] = {"targets": sorted(targets), "creator_outputs": outputs,
                                "logged_creator_outputs": sorted(logged),
                                "target_machine": machine(exe), "commands_sha256": sha(b / "compile_commands.json")}
        save()
    if controls["A"] != controls["B"]:
        raise ValueError("Source contents or non-PCH compile flags differ")

    def trial(arm, kind):
        b = out / arm
        info = receipt["arms"][arm]
        expected = info["targets"] + info["creator_outputs"]
        for obj in expected:
            (b / obj).unlink()
        log = b / ".ninja_log"
        previous = Counter(tuple(row) for row in log_rows(log))
        tag = f"{len(receipt['trials'])+1:03d}-{arm}"
        elapsed = invoke([nj, "-C", str(b), f"-j{a.jobs}", *info["targets"]], out / (tag+".log"), b)
        # A larger run may cause Ninja to compact earlier rows while opening the log.
        rows = (Counter(tuple(row) for row in log_rows(log)) - previous).elements()
        if (Counter(v[3].replace("\\", "/") for v in rows) != Counter(info["targets"] + info["logged_creator_outputs"])
                or not all((b / obj).is_file() for obj in expected)):
            raise ValueError(f"{tag}: Ninja did not rebuild exactly the expected outputs")
        before = {obj: sha(b / obj) for obj in info["targets"]}
        invoke([nj, "-C", str(b), f"-j{a.jobs}", "world_check"], out / (tag+"-link.log"), b)
        if any(sha(b / obj) != v for obj, v in before.items()):
            raise ValueError(f"{tag}: relinking replaced a measured object")
        invoke([str(b / "world_check.exe")], out / (tag+"-check.log"), b)
        receipt["trials"].append({"arm": arm, "kind": kind, "verified_outputs": expected,
                                  "seconds": elapsed if kind == "measured" else None})
        save()
        return elapsed

    for arm in "AB":
        trial(arm, "warmup")
    if not a.check_only:
        orders = ["AB", "AA", "BA"]
        for block in range(a.blocks):
            for pair in orders:
                x, y = [trial(arm, "measured") for arm in pair]
                receipt["pairs"].append({"block": block + 1, "order": pair, "seconds": [x, y],
                                         "difference": y - x if pair == "BA" else x - y})
            orders = orders[1:] + orders[:1]
        gaps = {p: [i["difference"] for i in receipt["pairs"] if i["order"] == p] for p in orders}
        ab, ba = (statistics.median(gaps[p]) for p in ("AB", "BA"))
        noise = max(map(abs, gaps["AA"]))
        receipt["screen"] = {"median_A_minus_B_AB_s": ab, "median_A_minus_B_BA_s": ba,
                             "max_abs_AA_s": noise, "cleared": min(ab, ba) > noise}
    receipt["status"] = "complete"
    save()
    print(receipt.get("screen", "Both functional and graph controls passed."))


if __name__ == "__main__":
    main()
