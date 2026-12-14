"""Screen the pinned generated ONNX source with the existing world PCH, retaining its exact warning exception."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

from product_graph import graph
from real_group import power_policy
from run import argv, machine, os_machine, sha, without_prefix
from warning_case import diagnostics, SUPPRESS


def empty_guard_slots(header):
    physical=header.read_bytes().splitlines()
    end=next((i for i,line in enumerate(physical) if line==b"#include <google/protobuf/port_def.inc>"),None)
    if end is None or end>40: raise ValueError("Unrecognized generated header preamble")
    guard,=[v[8:] for v in physical[:end] if re.fullmatch(rb"#ifndef GOOGLE_PROTOBUF_INCLUDED_\w+",v)]
    if b"#define "+guard not in physical[:end]: raise ValueError("Missing matching initial include guard")
    allowed=set()
    for number,line in enumerate(physical[:end],1):
        if not line or line.startswith(b"//") or line in (b"#ifndef "+guard,b"#define "+guard):
            if line.endswith(b"\\"): raise ValueError("Unexpected continued preamble line")
            allowed.add(number)
        elif line not in (b"#include <limits>",b"#include <string>"):
            raise ValueError("Unexpected generated preamble content before the first protobuf port scope")
    return allowed


def fingerprints(seq,allowed):
    def encode(v):return b"".join(str(n).encode()+b":"+line+b"\n" for n,line in v)
    data=encode(seq)
    kept=[(n,line) for n,line in seq if line or n not in allowed]
    return {"lines":len(seq),"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),
            "comparison_sha256":hashlib.sha256(encode(kept)).hexdigest(),
            "empty_prologue_locations":[n for n,line in seq if not line and n in allowed]}


def original_lines(args,cwd,files,log):
    pre=[v for v in args if v not in ("/c","-c","/showIncludes") and not v.startswith(("/Fo","-Fo","/Fd","-Fd","-clang:-M","/clang:-M"))]
    with log.open("xb") as err:
        raw=subprocess.check_output([pre[0],"/E",*pre[1:]],cwd=cwd,stderr=err)
    marker=re.compile(rb'^\s*#\s*(?:line\s+)?(\d+)\s+"((?:\\.|[^"\\])*)"(?:\s+\d+)*\s*$')
    names={f.as_posix().casefold():f.name for f in files}
    streams={f.name:[] for f in files}
    location=None;number=0
    for line in raw.splitlines():
        m=marker.match(line)
        if m:
            path=m[2].replace(b"\\\\",b"\\").decode("utf-8").replace("\\","/").casefold()
            location=names.get(path);number=int(m[1])
        else:
            if location is not None: streams[location].append((number,line))
            number+=1
    result={}
    for f in files:
        seq=streams[f.name]; data=b"\n".join(line for _,line in seq)
        token=b"ConstantInitialized" if f.suffix==".cc" else b"MessageLite"
        if len(seq)<50 or b"AttributeProto" not in data or token not in data: raise ValueError("Missing complete generated source provenance: "+f.name)
        result[f.name]=fingerprints(seq,empty_guard_slots(f) if f.suffix==".h" else set())
    return result,sha(log)


def redirected(args,obj):
    output=[]
    for v in args:
        if v[:3].lower() in ("/fo","-fo"): output.append(v[:3]+str(obj))
        elif v[:3].lower() in ("/fd","-fd"): output.append(v[:3]+str(obj.with_suffix(".pdb")))
        elif v.startswith(("-clang:-MF","/clang:-MF")): output.append(v[:10]+str(obj.with_suffix(".d")))
        elif v.startswith(("-clang:-MT","/clang:-MT")): output.append(v[:10]+str(obj))
        else: output.append(v)
    return output


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","build","reduction","output"): p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--pin",required=True)
    p.add_argument("--check-only",action="store_true")
    a=p.parse_args()
    root,b,reduction=(v.resolve(strict=True) for v in (a.source,a.build,a.reduction))
    out=a.output.resolve();package=Path(__file__).resolve().parent
    if (os.name!="nt" or any(os.getenv(v) for v in ("CL","_CL_","CXXFLAGS","LINK","_LINK_")) or
            any(v==out or v in out.parents for v in (root,b,package))):
        p.error("Use a Windows developer shell without compiler overrides and a separate fresh output root.")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    reduced=json.loads(reduction.read_text(encoding="utf-8-sig"))
    if (not re.fullmatch(r"[a-f0-9]{40}",a.pin) or git("rev-parse","HEAD")!=a.pin or git("status","--porcelain") or
            reduced["status"]!="complete" or not reduced["screen"]["cleared"] or not all(
                reduced["arms"][arm]["diagnostics"][arm+"-required"]["exit"] and
                not reduced["arms"][arm]["diagnostics"][arm+"-suppressed"]["exit"] for arm in "AB")):
        raise ValueError("Require the clean requested stock pin and passing warning-specific reduction")
    cache=(b/"CMakeCache.txt").read_text(encoding="utf-8-sig")
    home,=re.findall(r"^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$",cache,re.M)
    if Path(home).resolve()!=root: raise ValueError("Wrong stock source root")
    rel="modules/dnn/misc/onnx/opencv-onnx.pb.cc"
    source=root/rel; header=source.with_suffix(".h"); schema=root/"modules/dnn/src/onnx/opencv-onnx.proto"
    if not source.read_bytes().startswith(b"// Generated by the protocol buffer compiler."): raise ValueError("Expected the pinned generated implementation")
    commands,ordinary,users,creators,meta=graph(b)
    key,=[k for k in commands if k[0]=="<source>/"+rel]
    def sig(k):
        return [v for v in commands[k][1] if v.casefold()!=k[0].casefold() and not v.startswith(("/Fo","-Fo","/Fd","-Fd"))]
    candidate=sig(key)
    if (key in users or candidate.count(SUPPRESS)!=1 or len(creators)!=1 or not ordinary or
            any(sig(k)!=[v for v in candidate if v!=SUPPRESS] or k not in users for k in ordinary)):
        raise ValueError("The generated action is not exactly one warning option away from the original paid family")
    db=b/"compile_commands.json"; entries=json.loads(db.read_text(encoding="utf-8-sig"))
    entry,=[e for e in entries if (Path(e["directory"])/e["file"]).resolve()==source]
    use=next(k for k in sorted(ordinary) if k[0].startswith("<source>/") and "/<absolute-source>/" not in k[1])
    ordinary_entry,=[e for e in entries if (Path(e["directory"])/e["output"]).resolve()==b/use[1]]
    base=argv(entry);_,extra=without_prefix(argv(ordinary_entry))
    if (not extra or without_prefix(base)[1] or any(v[:3].lower() in ("/fi","-fi") for v in base) or
            base.count(SUPPRESS)!=1 or Path(entry["directory"]).resolve()!=b):
        raise ValueError("Unexpected forced include or warning switches in original command")
    wrapper,pch=[b/n for n in creators[0]]
    if users[use]!=creators[0] or not pch.is_file() or "stl_pch.hpp" not in wrapper.read_text():
        raise ValueError("Ordinary source does not use a verified existing world STL creator")
    new=[base[0],*extra,*base[1:]]
    if without_prefix(new)!=(base,extra): raise ValueError("Additional treatment is not exclusively the authentic prefix switches")
    native=os_machine();cc=Path(base[0]).resolve(strict=True)
    if cc.name.lower()!="clang-cl.exe" or (not a.check_only and machine(cc)!=native):
        p.error("Real-source clocks require native Windows clang-cl and native objects")
    out.mkdir(parents=True,exist_ok=False)
    hashes={v.relative_to(root).as_posix():sha(v) for v in (source,header,schema)}
    original_pch=sha(pch)
    result={"scope":"unchanged generated source with one marginal existing-PCH treatment; not a new creator, product commit or clean build",
            "status":"incomplete","check_only":a.check_only,"pin":a.pin,"source":rel,"source_sha256":hashes,"warning":SUPPRESS,
            "native_machine":native,"compiler_machine":machine(cc),"pch_sha256":original_pch,"original_users":len(users),
            "database_sha256":meta["compile_database_sha256"],"reduction_sha256":sha(reduction),"prefix_switches":extra,
            "ordinary":use,"original_args":base,"trials":[],"pairs":[]}
    def save(): (out/"result.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    save()
    args={"A":base,"B":new}
    result["diagnostics"]={arm:diagnostics(cmd,b,source,package/"warning-reuse/witness.cpp",out,arm) for arm,cmd in args.items()}
    results={}
    for label,cmd in (("A",base),("B",[base[0],"/FI"+str(wrapper),*base[1:]]),("AA",base)):
        results[label]=original_lines(cmd,b,(source,header),out/(label+"-preprocess.log"))
    result["generated_source_lines"]=results
    equal=results["A"][1]==results["B"][1] and all(results["A"][0][f.name]["comparison_sha256"]==
            results["B"][0][f.name]["comparison_sha256"] for f in (source,header))
    result["raw_generated_records_equal"]=results["A"]==results["B"]
    if results["A"]!=results["AA"] or not equal:
        result["status"]="held_generated_text_or_diagnostic";save()
        print("Generated implementation/header or emitted preprocessor diagnostics differ; do not time the proposed reuse.")
        return
    if not a.check_only: result["power"]=power_policy()
    def trial(arm,kind):
        folder=out/f"{len(result['trials'])+1:03d}-{arm}";folder.mkdir()
        obj=folder/"unit.obj"
        with (folder/"compiler.log").open("xb") as log:
            start=time.perf_counter_ns()
            process=subprocess.run(redirected(args[arm],obj),cwd=b,stdout=log,stderr=subprocess.STDOUT)
            elapsed=(time.perf_counter_ns()-start)/1e9
        if process.returncode or not obj.is_file():
            raise RuntimeError(f"Original generated source failed ({arm}, {kind}); see {folder/'compiler.log'}")
        buf=obj.read_bytes();big=buf[:4]==b"\x00\x00\xff\xff";off=6 if big else 0
        target=int.from_bytes(buf[off:off+2],"little")
        if not a.check_only and target!=native: raise ValueError("Real compiler object is not native")
        timestamp=8 if big else 4
        result["trials"].append({"arm":arm,"kind":kind,"seconds":elapsed if kind=="measured" else None,
            "target_machine":target,"dir":folder.name,"bytes":len(buf),"object_sha256":hashlib.sha256(buf).hexdigest(),
            "coff_without_timestamp":hashlib.sha256(buf[:timestamp]+bytes(4)+buf[timestamp+4:]).hexdigest()})
        save()
        return elapsed
    for arm in "AB":trial(arm,"warmup")
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for order in orders:
                if power_policy()!=result["power"]: raise ValueError("Power context changed before generated-source pair")
                x,y=[trial(v,"measured") for v in order]
                if power_policy()!=result["power"]: raise ValueError("Power context changed during generated-source pair")
                result["pairs"].append({"block":block,"order":order,"seconds":[x,y],"difference":y-x if order=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={o:[v["difference"] for v in result["pairs"] if v["order"]==o] for o in orders}
        ab,ba=[statistics.median(gaps[o]) for o in ("AB","BA")];noise=max(map(abs,gaps["AA"]))
        result["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,
                          "max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    if (sha(pch)!=original_pch or sha(db)!=result["database_sha256"] or any(sha(root/n)!=v for n,v in hashes.items()) or
            git("status","--porcelain") or git("rev-parse","HEAD")!=a.pin):
        raise ValueError("The original world prefix, compiler graph or pinned inputs changed")
    result["status"]="checked_without_timing" if a.check_only else "complete";save()
    print(result.get("screen","Original generated code, prefix and warning controls checked without timing."))


if __name__=="__main__":
    main()
