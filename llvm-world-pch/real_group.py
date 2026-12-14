"""Time a fresh STL PCH plus an exact source cohort in two newly configured OpenCV trees."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import statistics
import subprocess
import time

from run import argv, log_rows, machine, os_machine, sha, without_prefix


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "manifest", "definitions", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--cmake", default="cmake")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--blocks", type=int, default=3)
    a = p.parse_args()
    cm = shutil.which(a.cmake)
    if os.name != "nt" or not cm or not 1 <= a.jobs <= 8 or not 1 <= a.blocks <= 20:
        p.error("Use Windows, CMake 3.20+, 1..8 jobs and 1..20 blocks.")
    if any(os.getenv(v) for v in ("CL", "_CL_", "LINK", "_LINK_", "CFLAGS", "CXXFLAGS")):
        p.error("Remove ambient compiler/linker flags.")
    src, package, out = a.source.resolve(strict=True), Path(__file__).resolve().parent, a.output.resolve()
    if any(d == out or d in out.parents for d in (src, package)):
        p.error("Use a new private build/output root outside both source trees.")
    m = json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    git = lambda *s: subprocess.check_output(["git", "--no-optional-locks", "-C", str(src), *s], text=True).strip()
    if not re.fullmatch("[0-9a-f]{40}", m["pin"]) or git("rev-parse", "HEAD") != m["pin"] or git("status", "--porcelain"):
        raise ValueError("The complete OpenCV tree must be clean and at the manifest pin.")
    names = {}
    for item in m["included"]:
        name = item["source"]
        path = (src / name).resolve(strict=True)
        if (not re.fullmatch(r"[a-zA-Z0-9_./-]+\.(cpp|cc|cxx)", name) or
                path.relative_to(src).as_posix() != name or name in names or sha(path) != item["sha256"]):
            raise ValueError("Invalid source identity: " + name)
        names[name] = path
    if not names or len({PurePosixPath(n).parent for n in names}) != 1:
        raise ValueError("Expected one nonempty source directory")
    definitions = json.loads(a.definitions.read_text(encoding="utf-8-sig"))
    opts = {}
    for flag in definitions:
        match = re.fullmatch(r"-D(\w+)(?::\w+)?=(.*)", flag)
        if not match or match[1] in opts or match[1].startswith("COHORT_"):
            raise ValueError("Expected unique approved CMake -D definitions, not an arbitrary command.")
        opts[match[1]] = match[2]
    cc, nj = [Path(opts[k]).resolve(strict=True) for k in ("CMAKE_CXX_COMPILER", "CMAKE_MAKE_PROGRAM")]
    native = os_machine()
    if (cc.name.lower() != "clang-cl.exe" or machine(cc) != native or opts["CMAKE_BUILD_TYPE"] != "Release"
            or opts["CMAKE_EXPORT_COMPILE_COMMANDS"].upper() not in ("ON", "1", "TRUE")):
        raise ValueError("Expected the native release clang-cl compile database")
    out.mkdir(parents=True, exist_ok=False)
    print(f"Output: {out}", flush=True)
    listing = out / "sources.txt"
    listing.write_text("\n".join(names) + "\n", encoding="utf-8")
    report = {"scope": "paid selected source cohort only", "status": "incomplete", "stage": "intake",
              "pin": m["pin"], "definitions_sha256": sha(a.definitions), "manifest_sha256": sha(a.manifest),
              "package_sha256": {n: sha(package / n) for n in ("real_group.py", "run.py", "world_cohort.cmake", "stl.hpp")},
              "prior_include_sha256": (sha(Path(opts["CMAKE_PROJECT_OpenCV_INCLUDE"]))
                                       if opts.get("CMAKE_PROJECT_OpenCV_INCLUDE") else None),
              "jobs": a.jobs, "blocks": a.blocks, "native_machine": native, "sources": list(names),
              "arms": {}, "trials": [], "pairs": []}

    def save():
        (out / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    def invoke(phase, cmd, cwd):
        report["stage"] = phase
        save()
        print(phase, flush=True)
        log = out / (phase + ".log")
        with log.open("w", encoding="utf-8") as f:
            start = time.perf_counter_ns()
            code = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode
            elapsed = (time.perf_counter_ns() - start) / 1e9
        if code:
            raise RuntimeError(f"Exit {code} at {phase}; see {log}")
        return elapsed

    def norm(s, b):
        v = s.replace("\\", "/")
        for path, tag in ((src, "<source>"), (b, "<build>")):
            v = re.sub(re.escape(path.as_posix()), tag, v, flags=re.I)
        return v

    signature = None
    databases = {}
    by_path = {v: k for k, v in names.items()}
    for arm in "AB":
        b = out / arm
        flags = list(definitions)
        if arm == "B":
            chain = "CMAKE_PROJECT_OpenCV_INCLUDE"
            flags = [v for v in flags if not re.match(r"-D" + chain + r"(?::\w+)?=", v)]
            if opts.get(chain):
                flags.append("-DCOHORT_PRIOR_INCLUDE:FILEPATH=" + opts[chain])
            flags += ["-D" + chain + ":FILEPATH=" + str(package / "world_cohort.cmake"),
                      "-DCOHORT_SOURCE_LIST:FILEPATH=" + str(listing)]
        invoke(arm+"-configure", [cm, "-S", str(src), "-B", str(b), "-G", "Ninja", *flags], out)
        table, targets, creator, uses = {}, {}, [], set()
        db = b / "compile_commands.json"
        for e in json.loads(db.read_text(encoding="utf-8-sig")):
            cwd = Path(e["directory"])
            file, obj = [(cwd / e[k]).resolve() for k in ("file", "output")]
            rel = obj.relative_to(b).as_posix()
            world = "/CMakeFiles/opencv_world.dir/" in "/" + rel
            args = argv(e)
            if world and file.name == "cmake_pch.cxx":
                pch, = [v[3:] for v in args if v[:3].lower() in ("/fp", "-fp") and v[3:].lower().endswith(".pch")]
                if arm != "B" or not any(v[:3].lower() in ("/yc", "-yc") for v in args):
                    raise ValueError("Unexpected world PCH creation flags.")
                creator.append((rel, (cwd / pch).resolve().relative_to(b).as_posix()))
                continue
            flags_only, extra = without_prefix(args) if arm == "B" else (args, [])
            selected = world and file in by_path
            if bool(extra) != (selected and arm == "B"):
                raise ValueError(f"{arm}: wrong prefix scope at {file}")
            key = norm(str(file), b), rel
            clean = [norm(v, b) for v in flags_only]
            if key in table:
                raise ValueError(f"Duplicate configured entry: {key}")
            table[key] = clean
            if selected:
                name = by_path[file]
                if name in targets or obj.suffix.lower() != ".obj" or cwd.resolve() != b:
                    raise ValueError(f"Ambiguous source command: {name}")
                targets[name] = rel
                infile = norm(str(file), b).casefold()
                if sum(v.casefold() == infile for v in clean) != 1:
                    raise ValueError(f"Missing/ambiguous compiler input: {name}")
                sig = [v for v in clean if v.casefold() != infile and not v.startswith(("/Fo", "-Fo", "/Fd", "-Fd"))]
                if signature is None:
                    signature = sig
                if sig != signature or ("signature" in m and sig != m["signature"]):
                    raise ValueError(f"Different non-output flags: {name}")
                if extra:
                    side, = [v[3:] for v in extra if v[:3].lower() in ("/fp", "-fp")]
                    uses.add((cwd / side).resolve().relative_to(b).as_posix())
        if set(targets) != names.keys() or len(creator) != int(arm == "B"):
            raise ValueError(f"{arm}: incomplete cohort or unexpected creator")
        if creator and (len(uses) != 1 or creator[0][1] not in uses or not Path(creator[0][1]).name.startswith("cmake_pch.")):
            raise ValueError("Workers do not reference the actual creator output")
        databases[arm] = table
        report["arms"][arm] = {"targets": targets, "creator_outputs": list(creator[0]) if creator else [],
                               "database_sha256": sha(db)}
        save()
    if databases["A"] != databases["B"]:
        diff = [k for k in databases["A"].keys() | databases["B"].keys()
                if databases["A"].get(k) != databases["B"].get(k)]
        raise ValueError(f"Non-PCH compile commands differ: {diff[:3]}")
    report["equal_original_commands"] = len(databases["A"])
    for arm in "AB":
        b, info = out / arm, report["arms"][arm]
        invoke(arm+"-prerequisites", [str(nj), "-C", str(b), f"-j{a.jobs}", *info["targets"].values()], b)
        generated = info["creator_outputs"]
        logged = {v[3].replace("\\", "/") for v in log_rows(b / ".ninja_log")} & set(generated)
        if generated and (generated[0] not in logged or not all((b / n).is_file() for n in generated)):
            raise ValueError("CMake PCH creation object or side output missing")
        info["logged_creator_outputs"] = sorted(logged)
        save()

    def trial(arm, kind):
        info, b = report["arms"][arm], out / arm
        objects = info["targets"]
        for n in [*objects.values(), *info["creator_outputs"]]:
            path = (b / n).resolve(strict=True)
            path.relative_to(b)
            if path.suffix.lower() not in (".obj", ".pch"):
                raise ValueError("Not a cohort object or PCH: " + n)
            path.unlink()
        log = b / ".ninja_log"
        old = Counter(tuple(v) for v in log_rows(log))
        tag = f"{len(report['trials'])+1:03d}-{arm}"
        elapsed = invoke(tag, [str(nj), "-C", str(b), f"-j{a.jobs}", *objects.values()], b)
        delta = (Counter(tuple(v) for v in log_rows(log)) - old).elements()
        if Counter(v[3].replace("\\", "/") for v in delta) != Counter([*objects.values(), *info["logged_creator_outputs"]]):
            raise ValueError(f"{tag}: unexpected or missing Ninja actions")
        records = []
        for source, n in objects.items():
            obj = b / n
            with obj.open("rb") as f:
                h = f.read(8)
            offset = 6 if h[:4] == b"\0\0\xff\xff" else 0
            if int.from_bytes(h[offset:offset+2], "little") != native:
                raise ValueError(f"{tag}: non-native/non-COFF object {n}")
            records.append({"file": source, "bytes": obj.stat().st_size, "sha256": sha(obj)})
        if not all((b / n).stat().st_size for n in info["creator_outputs"]):
            raise ValueError(f"{tag}: empty creator output")
        report["trials"].append({"arm": arm, "kind": kind, "dir": tag, "objects": records,
                                 "seconds": elapsed if kind == "measured" else None})
        save()
        return elapsed

    for arm in "AB":
        trial(arm, "warmup")
    order = ["AB", "AA", "BA"]
    for block in range(a.blocks):
        for pair in order:
            x, y = [trial(arm, "measured") for arm in pair]
            report["pairs"].append({"block": block + 1, "order": pair, "seconds": [x, y],
                                    "difference": y - x if pair == "BA" else x - y})
        order = order[1:] + order[:1]
    gaps = {p: [i["difference"] for i in report["pairs"] if i["order"] == p] for p in order}
    ab, ba = (statistics.median(gaps[p]) for p in ("AB", "BA"))
    noise = max(map(abs, gaps["AA"]))
    report["screen"] = {"median_A_minus_B_AB_s": ab, "median_A_minus_B_BA_s": ba,
                        "max_abs_AA_s": noise, "cleared": min(ab, ba) > noise}
    if git("status", "--porcelain") or git("rev-parse", "HEAD") != m["pin"]:
        raise ValueError("The source worktree changed during measurement")
    report["status"] = "complete"
    save()
    print(report["screen"])


if __name__ == "__main__":
    main()
