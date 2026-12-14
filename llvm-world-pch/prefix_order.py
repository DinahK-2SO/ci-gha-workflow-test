"""Compare original and forced private-header preprocessing on the pinned real vendor sources. No timing."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from harfbuzz_prefix import configured_population
from run import argv, sha


def first_difference(x, y):
    length = min(len(x), len(y))
    off = 0
    while off + 65536 <= length and x[off:off+65536] == y[off:off+65536]:
        off += 65536
    return next((i for i in range(off, length) if x[i] != y[i]), length)


def digest(s):
    return hashlib.sha256(s).hexdigest()


def emit(command, cwd):
    proc = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    diag = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode or any("fminimize-whitespace" in v and ("unused" in v or "unknown" in v) for v in diag.splitlines()):
        raise RuntimeError(f"Preprocessing failed ({proc.returncode}): {diag.splitlines()[-4:]}")
    return proc.stdout, {"bytes": len(proc.stdout), "sha256": digest(proc.stdout), "diagnostics_sha256": digest(proc.stderr)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "paid", "manifest", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    opt = parser.parse_args()
    src, paid, mf, out = (p.resolve() for p in (opt.source,opt.paid,opt.manifest,opt.output))
    if os.name!="nt" or any(os.getenv(v) for v in ("CL","_CL_","CFLAGS","CXXFLAGS")):
        parser.error("Use a Windows developer shell without compiler flag overrides.")
    if any(v==out or v in out.parents for v in (src,paid,Path(__file__).resolve().parent)):
        parser.error("Use a new private output directory outside the input trees.")
    read = lambda p: json.loads(p.read_text(encoding="utf-8-sig"))
    result, frozen = read(paid/"result.json"), read(mf)
    if (result["status"]!="complete" or not result["screen"]["cleared"] or result["target"]!="libharfbuzz"
            or result["manifest_sha256"]!=sha(mf) or result["pin"]!=frozen["pin"]):
        raise ValueError("A passing real archive and its exact selection manifest are required")
    stock = paid/"A"
    population = configured_population(src,stock)
    if (population["pin"]!=frozen["pin"] or population["vendor_tree"]!=frozen["vendor_tree"] or
            population["signature"]!=tuple(frozen["signature"]) or any(
                {v["source"]:v["sha256"] for v in population[k]}!={v["source"]:v["sha256"] for v in frozen[k]}
                for k in ("included","excluded"))):
        raise ValueError("The live source or command population differs from the frozen one")
    direct = src/"3rdparty/harfbuzz/src/hb.hh"
    creator, = [v for v in result["arms"]["B"]["creator_outputs"] if v.endswith(".obj")]
    wrapper = (paid/"B"/creator).with_name("cmake_pch.hxx")
    if direct.as_posix().casefold() not in wrapper.read_text().replace("\\","/").casefold():
        raise ValueError("Unexpected CMake prefix")
    db = stock/"compile_commands.json"
    if sha(db)!=result["arms"]["A"]["database_sha256"]:
        raise ValueError("Compiler commands changed")
    entries = {}
    for e in read(db):
        obj=(Path(e["directory"])/e["output"]).resolve().relative_to(stock).as_posix()
        if "/CMakeFiles/libharfbuzz.dir/" in "/"+obj:
            name=(Path(e["directory"])/e["file"]).resolve().relative_to(src).as_posix()
            if name in entries:
                raise ValueError("Duplicate vendor command: "+name)
            entries[name]=e
    if set(entries)!=set(result["sources"]):
        raise ValueError("Incomplete real source population")
    out.mkdir(parents=True,exist_ok=False)
    cc = argv(next(iter(entries.values())))[0]
    controls = {
        "original": '#pragma pack(push,1)\nstruct S { char c; int n; };\n#pragma pack(pop)\nconst char s[] = "a  b";\n',
        "format": '#pragma pack(push,1)\nstruct  S{char c;/*x*/int  n;};\n#pragma pack(pop)\nconst char s[]="a  b";\n',
    }
    controls["literal"] = controls["original"].replace("a  b","a b")
    controls["packing"] = controls["original"].replace("push,1","push,4")
    checks={}
    for name, text in controls.items():
        f=out/(name+".cpp");f.write_text(text,encoding="ascii")
        _,checks[name]=emit([cc,"/nologo","/EP","/clang:-fminimize-whitespace",str(f)],out)
    if (checks["format"]["sha256"]!=checks["original"]["sha256"] or any(
            checks[k]["sha256"]==checks["original"]["sha256"] for k in ("literal","packing"))):
        raise ValueError("Compiler token-printing controls are not discriminating")
    report={"scope":"compiler-minimized textual output and emitted diagnostics, not serialized PCH, product behavior or elapsed time",
            "status":"incomplete","pin":result["pin"],"manifest_sha256":sha(mf),"compiler_sha256":sha(Path(cc)),
            "header_sha256":sha(direct),"wrapper_sha256":sha(wrapper),"controls":checks,"files":{}}
    def save():
        (out/"result.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    save()
    selected=set(result["pch_sources"])
    for name,e in entries.items():
        raw=argv(e);cwd=Path(e["directory"]);file=src/name
        if sum(v.replace("\\","/").casefold()==file.as_posix().casefold() for v in raw)!=1:
            raise ValueError("Expected one exact source argument")
        args=[raw[0],"/EP","/clang:-fminimize-whitespace",*[v for v in raw[1:] if v not in ("/c","-c")
               and not v.startswith(("/Fo","-Fo","/Fd","-Fd"))]]
        origin,r0=emit(args,cwd);modes={}
        for tag,header in (("direct",direct),("wrapper",wrapper)):
            data,obs=emit([args[0],"/FI"+str(header),*args[1:]],cwd)
            obs["same_text"]=data==origin
            obs["same_diagnostics"]=obs["diagnostics_sha256"]==r0["diagnostics_sha256"]
            if not obs["same_text"]:
                obs["first_difference_offset"]=first_difference(origin,data)
            modes[tag]=obs
        repeat,r1=emit(args,cwd)
        report["files"][name]={"in_initial_cohort":name in selected,"original":r0,"unchanged_repeat":r1,
            "stable_AA":repeat==origin and r0["diagnostics_sha256"]==r1["diagnostics_sha256"],**modes}
        save()
    if configured_population(src,stock)!=population or sha(db)!=result["arms"]["A"]["database_sha256"]:
        raise ValueError("Inputs changed during preprocessing")
    counts=Counter()
    for v in report["files"].values():
        counts["stable_AA"]+=v["stable_AA"]
        for tag in ("direct","wrapper"):
            counts[tag+"_equivalent"]+=v["stable_AA"] and v[tag]["same_text"] and v[tag]["same_diagnostics"]
    total=len(entries)
    report["counts"]=dict(counts)
    report["strict_transfer_candidate"]=all(counts[k]==total for k in ("stable_AA","direct_equivalent","wrapper_equivalent"))
    report["status"]="complete"
    save()
    print(f"{total} real sources; {dict(counts)}; strict textual transfer candidate={report['strict_transfer_candidate']}")


if __name__=="__main__":
    main()
