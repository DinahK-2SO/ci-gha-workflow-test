"""Time a fresh private PCH and its real source cohort; optionally pay for the entire bundled archive."""

import argparse
from collections import Counter
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import statistics
import subprocess
import time

from run import argv, check_vendor_diagnostic, log_rows, machine, os_machine, sha, without_prefix
from product_graph import canonical_object


def product_intake(source, candidate, evidence, manifest, compiler, sources):
    def git(tree, *args):
        return subprocess.check_output(["git","--no-optional-locks","-C",str(tree),*args],text=True).strip()
    parent = git(source,"rev-parse","HEAD")
    pin = git(candidate,"rev-parse","HEAD")
    paths = git(candidate,"diff","--name-only",parent,pin).splitlines()
    if (git(candidate,"rev-list","--parents","-n","1",pin).split() != [pin,parent] or
            git(candidate,"status","--porcelain") or not paths or any(
                Path(p).name != "CMakeLists.txt" and not p.endswith(".cmake") for p in paths)):
        raise ValueError("Expected a clean, direct build-files-only product child of the source")
    order = json.loads(evidence.read_text(encoding="utf-8-sig"))
    if (order["status"]!="complete" or not order["strict_transfer_candidate"] or order["pin"]!=parent or
            order["manifest_sha256"]!=sha(manifest) or order["compiler_sha256"]!=sha(compiler) or
            order["header_sha256"]!=sha(candidate/"3rdparty/harfbuzz/src/hb.hh") or
            set(order["files"])!=set(sources) or not all(
                row["stable_AA"] and all(row[m]["same_text"] and row[m]["same_diagnostics"] for m in ("direct","wrapper"))
                for row in order["files"].values())):
        raise ValueError("The exact source population lacks stable direct-header and wrapper equivalence")
    return pin


def static_archive(tree, target):
    reply = tree / ".cmake/api/v1/reply"
    ix = json.loads(sorted(reply.glob("index-*.json"))[-1].read_text())
    model = json.loads((reply / ix["reply"]["codemodel-v2"]["jsonFile"]).read_text())
    config, = [v for v in model["configurations"] if v["name"] == "Release"]
    ref, = [v for v in config["targets"] if v["name"] == target]
    product = json.loads((reply / ref["jsonFile"]).read_text())
    if product["type"] != "STATIC_LIBRARY":
        raise ValueError(f"{target} is not a static library")
    archive, = [v["path"] for v in product["artifacts"] if v["path"].lower().endswith(".lib")]
    return (tree / archive).resolve().relative_to(tree).as_posix()


def archive_inputs(ninja, tree, archive, objects, creator, log):
    data = subprocess.check_output([str(ninja), "-C", str(tree), "-t", "query", archive], text=True)
    log.write_text(data, encoding="utf-8")
    lines = data.splitlines()
    start, = [i for i,v in enumerate(lines) if v.startswith("  input: ") and "STATIC_LIBRARY" in v]
    stop, = [i for i,v in enumerate(lines) if v == "  outputs:"]
    explicit = [(tree/v.strip()).resolve().relative_to(tree).as_posix() for v in lines[start+1:stop]
                if v.startswith("    ") and not v.strip().startswith("|")]
    members = set(explicit)
    original = set(objects)
    if len(explicit) != len(members) or (members != original and members != original | set(creator[:1])):
        raise ValueError("The archive rule does not contain exactly the original objects and any actual creator object")
    return {"original_objects":len(original),"includes_creator_object":bool(members-original),"query_sha256":sha(log)}


def power_policy():
    class Status(ctypes.Structure):
        _fields_ = [(k, ctypes.c_ubyte) for k in ("ac","flags","percent","saver")] + [
            ("remaining",wintypes.DWORD),("full",wintypes.DWORD)]
    s = Status()
    query = ctypes.WinDLL("kernel32",use_last_error=True).GetSystemPowerStatus
    query.argtypes = [ctypes.POINTER(Status)]
    if not query(ctypes.byref(s)):
        raise ctypes.WinError(ctypes.get_last_error())
    guid, = re.findall(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
                       subprocess.check_output(["powercfg.exe","/getactivescheme"]),re.I)
    scheme = guid.decode("ascii").lower()
    settings = subprocess.check_output(["powercfg.exe","/query",scheme])
    return {"scheme":scheme,"settings_sha256":hashlib.sha256(settings).hexdigest(),"ac":s.ac,"saver":s.saver}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "manifest", "definitions", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--cmake", default="cmake")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--blocks", type=int, default=3)
    p.add_argument("--target", choices=("opencv_world", "libharfbuzz"), default="opencv_world")
    p.add_argument("--product-source", type=Path, help="clean bundled-library product child; no experimental hook is injected")
    p.add_argument("--order-evidence", type=Path, help="complete all-source prefix_order.py result for that product boundary")
    p.add_argument("--check-only", action="store_true", help="verify real objects and native action membership without measuring pairs")
    a = p.parse_args()
    cm = shutil.which(a.cmake)
    if os.name != "nt" or not cm or not 1 <= a.jobs <= 8 or not 1 <= a.blocks <= 20:
        p.error("Use Windows, CMake 3.20+, 1..8 jobs and 1..20 blocks.")
    if any(os.getenv(v) for v in ("CL", "_CL_", "LINK", "_LINK_", "CFLAGS", "CXXFLAGS")):
        p.error("Remove ambient compiler/linker flags.")
    src, package, out = a.source.resolve(strict=True), Path(__file__).resolve().parent, a.output.resolve()
    product = a.product_source.resolve(strict=True) if a.product_source else None
    if bool(product) != bool(a.order_evidence) or (product and a.target != "libharfbuzz"):
        p.error("A real vendor product requires both --product-source and --order-evidence.")
    if any(d == out or d in out.parents for d in (src, package, product) if d):
        p.error("Use a new private build/output root outside both source trees.")
    m = json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    git = lambda *s: subprocess.check_output(["git", "--no-optional-locks", "-C", str(src), *s], text=True).strip()
    if not re.fullmatch("[0-9a-f]{40}", m["pin"]) or git("rev-parse", "HEAD") != m["pin"] or git("status", "--porcelain"):
        raise ValueError("The complete OpenCV tree must be clean and at the manifest pin.")
    vendor = a.target == "libharfbuzz"
    selected_names = [v["source"] for v in m["included"]]
    members = list(m["included"])
    if vendor:
        from harfbuzz_prefix import population
        pinned = population(src)
        if (m.get("target") != a.target or m.get("vendor_tree") != pinned["vendor_tree"] or not m.get("signature") or
                any({v["source"]:v["sha256"] for v in m[k]} != {v["source"]:v["sha256"] for v in pinned[k]}
                    for k in ("included","excluded")) or m.get("anchor") not in selected_names):
            raise ValueError("The complete vendor population must match the pinned first-header selection")
        members += m["excluded"]
    names = {}
    for item in members:
        name = item["source"]
        path = (src / name).resolve(strict=True)
        if (not re.fullmatch(r"[a-zA-Z0-9_./-]+\.(cpp|cc|cxx)", name) or
                path.relative_to(src).as_posix() != name or name in names or sha(path) != item["sha256"]):
            raise ValueError("Invalid source identity: " + name)
        names[name] = path
    if not selected_names or (not vendor and len({PurePosixPath(n).parent for n in names}) != 1):
        raise ValueError("Expected a nonempty directory cohort or the verified vendor target")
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
    if product:
        product_pin = product_intake(src,product,a.order_evidence,a.manifest,cc,names)
        selected_names = list(names)
    out.mkdir(parents=True, exist_ok=False)
    print(f"Output: {out}", flush=True)
    listing = out / "sources.txt"
    listing.write_text("\n".join(selected_names) + "\n", encoding="utf-8")
    report = {"scope": "all static target objects and archive, including fresh PCH" if vendor else "paid selected source cohort only",
              "status": "incomplete", "stage": "intake", "target": a.target, "pch_sources": selected_names,
              "check_only": a.check_only,
              "pin": m["pin"], "definitions_sha256": sha(a.definitions), "manifest_sha256": sha(a.manifest),
              "package_sha256": {n: sha(package / n) for n in ("real_group.py", "run.py", "world_cohort.cmake", "stl.hpp", "harfbuzz_prefix.py")},
              "prior_include_sha256": (sha(Path(opts["CMAKE_PROJECT_OpenCV_INCLUDE"]))
                                       if opts.get("CMAKE_PROJECT_OpenCV_INCLUDE") else None),
              "jobs": a.jobs, "blocks": a.blocks, "native_machine": native, "sources": list(names),
              "arms": {}, "trials": [], "pairs": []}
    if vendor:
        report["power_policy"] = power_policy()
    if product:
        report.update(product_pin=product_pin,order_evidence_sha256=sha(a.order_evidence))
        report["package_sha256"]["product_graph.py"] = sha(package/"product_graph.py")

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

    def norm(s, b, root):
        v = s.replace("\\", "/")
        for path, tag in ((root, "<source>"), (b, "<build>")):
            v = re.sub(re.escape(path.as_posix())+r'(?=/|$|[";])', tag, v, flags=re.I)
        return v

    signature = None
    databases = {}
    diagnostic_entries = {}
    for arm in "AB":
        b = out / arm
        root = product if arm == "B" and product else src
        by_path = {root/k: k for k in names}
        flags = list(definitions)
        if "CMAKE_INSTALL_PREFIX" in opts:
            flags = [v for v in flags if not re.match(r"-DCMAKE_INSTALL_PREFIX(?::\w+)?=", v)]
            flags.append("-DCMAKE_INSTALL_PREFIX:PATH=" + str(b / "install"))
        if vendor:
            query = b / ".cmake/api/v1/query"
            query.mkdir(parents=True, exist_ok=False)
            (query / "codemodel-v2").touch()
        if arm == "B" and not product:
            chain = "CMAKE_PROJECT_OpenCV_INCLUDE"
            flags = [v for v in flags if not re.match(r"-D" + chain + r"(?::\w+)?=", v)]
            if opts.get(chain):
                flags.append("-DCOHORT_PRIOR_INCLUDE:FILEPATH=" + opts[chain])
            flags += ["-D" + chain + ":FILEPATH=" + str(package / "world_cohort.cmake"),
                      "-DCOHORT_SOURCE_LIST:FILEPATH=" + str(listing), "-DCOHORT_TARGET=" + a.target]
        invoke(arm+"-configure", [cm, "-S", str(root), "-B", str(b), "-G", "Ninja", *flags], out)
        table, targets, creator, uses, headers = {}, {}, [], set(), set()
        creator_header = None
        db = b / "compile_commands.json"
        for e in json.loads(db.read_text(encoding="utf-8-sig")):
            cwd = Path(e["directory"])
            file, obj = [(cwd / e[k]).resolve() for k in ("file", "output")]
            rel = obj.relative_to(b).as_posix()
            owner = "/CMakeFiles/" + a.target + ".dir/" in "/" + rel
            args = argv(e)
            if owner and file.name == "cmake_pch.cxx":
                pch, = [v[3:] for v in args if v[:3].lower() in ("/fp", "-fp") and v[3:].lower().endswith(".pch")]
                header, = [v[3:] for v in args if v[:3].lower() in ("/yc","-yc")]
                creator_header = (cwd/header).resolve(strict=True)
                expected_prefix = root/"3rdparty/harfbuzz/src/hb.hh" if vendor else package/"stl.hpp"
                if (arm != "B" or creator_header.name!="cmake_pch.hxx" or
                        expected_prefix.as_posix().casefold() not in creator_header.read_text(
                            encoding="utf-8-sig").replace("\\","/").casefold()):
                    raise ValueError("Unexpected cohort PCH creation flags.")
                creator.append((rel, (cwd / pch).resolve().relative_to(b).as_posix()))
                continue
            flags_only, extra = without_prefix(args) if owner else (args, [])
            measured = owner and file in by_path
            if vendor and owner and not measured:
                raise ValueError("Unaccounted static-target input: " + str(file))
            if bool(extra) != (measured and by_path[file] in selected_names and arm == "B"):
                raise ValueError(f"{arm}: wrong prefix scope at {file}")
            canonical = canonical_object(rel,file,root)
            key = norm(str(file), b, root), canonical
            clean = []
            for v in flags_only:
                if canonical != rel and v[:3].lower() in ("/fo","-fo"):
                    dest = Path(v[3:])
                    if (cwd/dest).resolve()!=obj:
                        raise ValueError("Object flag disagrees with compile database: "+v)
                    clean.append(v[:3]+("<build>/" if dest.is_absolute() else "")+canonical)
                else:
                    clean.append(norm(v,b,root))
            if key in table:
                raise ValueError(f"Duplicate configured entry: {key}")
            table[key] = clean
            if measured:
                name = by_path[file]
                if vendor and name == m["anchor"]:
                    diagnostic_entries[arm] = e
                if name in targets or obj.suffix.lower() != ".obj" or cwd.resolve() != b:
                    raise ValueError(f"Ambiguous source command: {name}")
                targets[name] = rel
                infile = norm(str(file), b, root).casefold()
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
                    use, = [v[3:] for v in extra if v[:3].lower() in ("/yu","-yu")]
                    forced, = [v[3:] for v in extra if v[:3].lower() in ("/fi","-fi")]
                    headers.add(((cwd/use).resolve(),(cwd/forced).resolve()))
        if set(targets) != names.keys() or len(creator) != int(arm == "B"):
            raise ValueError(f"{arm}: incomplete cohort or unexpected creator")
        if creator and (len(uses) != 1 or creator[0][1] not in uses or not Path(creator[0][1]).name.startswith("cmake_pch.")
                        or headers != {(creator_header,creator_header)}):
            raise ValueError("Workers do not reference the actual creator output")
        databases[arm] = table
        report["arms"][arm] = {"targets": targets, "creator_outputs": list(creator[0]) if creator else [],
                               "database_sha256": sha(db), "archive": static_archive(b,a.target) if vendor else None}
        save()
    if databases["A"] != databases["B"]:
        diff = [k for k in databases["A"].keys() | databases["B"].keys()
                if databases["A"].get(k) != databases["B"].get(k)]
        raise ValueError(f"Non-PCH compile commands differ: {diff[:3]}")
    report["equal_original_commands"] = len(databases["A"])
    for arm in "AB":
        b, info = out / arm, report["arms"][arm]
        requests = [info["archive"]] if vendor else list(info["targets"].values())
        invoke(arm+"-prerequisites", [str(nj), "-C", str(b), f"-j{a.jobs}", *requests], b)
        generated = info["creator_outputs"]
        rows = log_rows(b / ".ninja_log")
        logged = {v[3].replace("\\", "/") for v in rows} & set(generated)
        if generated and (generated[0] not in logged or not all((b / n).is_file() for n in generated)):
            raise ValueError("CMake PCH creation object or side output missing")
        info["logged_creator_outputs"] = sorted(logged)
        info["logged_archive_outputs"] = []
        if vendor:
            archive = b / info["archive"]
            info["archive_membership"] = archive_inputs(nj,b,info["archive"],info["targets"].values(),generated,
                                                        out/(arm+"-archive-inputs.log"))
            archive_rows = [v for v in rows if (b / v[3]).resolve() == archive]
            if not archive.is_file() or len({(v[0],v[1],v[4]) for v in archive_rows}) != 1:
                raise ValueError("Expected one actual archive action")
            info["logged_archive_outputs"] = [v[3].replace("\\","/") for v in archive_rows]
            check_vendor_diagnostic(diagnostic_entries[arm],out,arm)
            info["prototype_control_sha256"] = sha(out / (arm+"-prototype-control.log"))
        save()

    def trial(arm, kind):
        info, b = report["arms"][arm], out / arm
        objects = info["targets"]
        for n in [*objects.values(), *info["creator_outputs"], *([info["archive"]] if vendor else [])]:
            path = (b / n).resolve(strict=True)
            path.relative_to(b)
            if path.suffix.lower() not in (".obj", ".pch") and not (vendor and n == info["archive"] and path.suffix.lower() == ".lib"):
                raise ValueError("Not an owned cohort object, PCH or selected archive: " + n)
            path.unlink()
        log = b / ".ninja_log"
        if vendor and power_policy() != report["power_policy"]:
            raise ValueError("Observed power context changed before a library trial")
        old = Counter(tuple(v) for v in log_rows(log))
        tag = f"{len(report['trials'])+1:03d}-{arm}"
        requests = [info["archive"]] if vendor else list(objects.values())
        elapsed = invoke(tag, [str(nj), "-C", str(b), f"-j{a.jobs}", *requests], b)
        if vendor and power_policy() != report["power_policy"]:
            raise ValueError("Observed power context changed during a library trial")
        delta = (Counter(tuple(v) for v in log_rows(log)) - old).elements()
        if Counter(v[3].replace("\\", "/") for v in delta) != Counter([*objects.values(), *info["logged_creator_outputs"], *info["logged_archive_outputs"]]):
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
        if vendor:
            with (b/info["archive"]).open("rb") as f:
                if f.read(8) != b"!<arch>\n":
                    raise ValueError(f"{tag}: missing real archive contents")
        report["trials"].append({"arm": arm, "kind": kind, "dir": tag, "objects": records,
                                 "archive_sha256": sha(b/info["archive"]) if vendor else None,
                                 "seconds": elapsed if kind == "measured" else None})
        save()
        return elapsed

    for arm in "AB":
        trial(arm, "warmup")
    def verify_pins():
        if git("status", "--porcelain") or git("rev-parse","HEAD") != m["pin"]:
            raise ValueError("The stock source worktree changed during the campaign")
        if product and product_intake(src,product,a.order_evidence,a.manifest,cc,names) != product_pin:
            raise ValueError("The candidate source or order evidence changed during the campaign")
    if a.check_only:
        verify_pins()
        report["status"] = "checked_without_timing"
        save()
        print("Both paid graphs and native outputs checked; no timing decision.")
        return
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
    verify_pins()
    report["status"] = "complete"
    save()
    print(report["screen"])


if __name__ == "__main__":
    main()
