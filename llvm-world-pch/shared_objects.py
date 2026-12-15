"""Pay for two complete executables: two copies or one proven-compatible copy of each helper object."""

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import time

from real_group import power_policy
from run import argv, log_rows, machine, os_machine, sha


def helper_signature(words,source_index,tree,obj):
    private=tree/(obj.split(".dir/",1)[0]+".dir")
    signature=[]
    for i,v in enumerate(words):
        if i==source_index or v[:3].lower() in ("/fo","-fo"):continue
        if v[:3].lower() in ("/fd","-fd"):
            path=v[3:].replace("<build>/",tree.as_posix()+"/")
            if (not path or (tree/path).resolve()!=private or any(x.lower() in
                    ("/zi","-zi","/z7","-z7","/debug","-debug") or x.lower().startswith(("-g","/clang:-g")) for x in words)):
                raise ValueError("Only a target-private unused Release PDB directory may vary between owners")
            v=v[:3]+"<owner-private-pdb-directory>"
        signature.append(v)
    return signature


def graph(tree,source,targets,shared_owner,helpers,mains,shared):
    seen={};signatures=defaultdict(list)
    for e in json.loads((tree/"compile_commands.json").read_text(encoding="utf-8-sig")):
        cwd=Path(e["directory"]);file=(cwd/e["file"]).resolve();obj=(cwd/e["output"]).resolve().relative_to(tree).as_posix()
        owner,=re.findall(r"(?:^|/)CMakeFiles/([^/]+)\.dir/",obj)
        if owner not in (*targets,shared_owner):continue
        rel=file.relative_to(source).as_posix()
        args=argv(e);i,=[i for i,v in enumerate(args) if v.replace("\\","/").casefold()==file.as_posix().casefold()]
        fo,=[v[3:] for v in args if v[:3].lower() in ("/fo","-fo")]
        if (cwd/fo).resolve()!=tree/obj or (owner,rel) in seen:raise ValueError("Wrong or repeated original compile action")
        flags=helper_signature(args,i,tree,obj)
        if any(v[:3].lower() in ("/yu","-yu","/yc","-yc") or v=="-include-pch" for v in flags):
            raise ValueError("This is an object-ownership test, not a PCH comparison")
        seen[owner,rel]=obj;signatures[rel].append(flags)
    expected={(t,mains[t]) for t in targets}
    expected.update((t,h) for t in ((shared_owner,) if shared else targets) for h in helpers)
    if set(seen)!=expected or any(any(f!=ss[0] for f in ss) for ss in signatures.values()):
        raise ValueError("Source ownership or the duplicated helpers' true compile settings differ")
    return seen,{k:v[0] for k,v in signatures.items()}


def link_objects(ninja,tree,exe,expected,log):
    q=subprocess.check_output([ninja,"-C",str(tree),"-t","query",exe],text=True)
    log.write_text(q,encoding="utf-8")
    inputs=q.split("  outputs:",1)[0].splitlines()
    if len([v for v in inputs if "EXECUTABLE_LINKER" in v])!=1: raise ValueError("Not the real executable link rule")
    actual=[(tree/v.strip()).resolve().relative_to(tree).as_posix() for v in inputs
            if v.startswith("    ") and not v.strip().startswith("|") and v.strip().lower().endswith(".obj")]
    if Counter(actual)!=Counter(expected):raise ValueError("Link does not contain its own main and exactly one of each helper")
    return sha(log)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--opencv-dir",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--compiler",default=os.getenv("CXX") or "clang-cl")
    p.add_argument("--cmake",default="cmake");p.add_argument("--ninja",default="ninja")
    p.add_argument("--jobs",default=4,type=int);p.add_argument("--check-only",action="store_true")
    a=p.parse_args()
    pkg=Path(__file__).resolve().parent;src=pkg/"tutorial-shared";out=a.output.resolve();opencv=a.opencv_dir.resolve(strict=True)
    if os.name!="nt" or not 1<=a.jobs<=8 or any(os.getenv(v) for v in ("CL","_CL_","CXXFLAGS","LINK","_LINK_")) or any(
            v==out or v in out.parents for v in (pkg,opencv)):p.error("Use a clean Windows developer shell and a separate new output root")
    cc,cm,nj=[shutil.which(v) for v in (a.compiler,a.cmake,a.ninja)]
    if not all((cc,cm,nj)) or Path(cc).name.casefold()!="clang-cl.exe":p.error("Expected Windows clang-cl, CMake and Ninja")
    native=os_machine()
    if not a.check_only and machine(Path(cc))!=native:p.error("Non-native compilers are functional-only")
    targets=("register_check","detect_check");owner="same_helpers"
    helpers={"total.cpp","peak.cpp","corners.cpp","center.cpp","magnitude.cpp","difference.cpp"}
    mains={t:t+".cpp" for t in targets}; exes=[t+".exe" for t in targets]
    reference={"register_check":"registration inputs: 8 4 3 4 10 5","detect_check":"detection inputs: 1 6 1 -3 11 -9"}
    out.mkdir(parents=True,exist_ok=False)
    result={"scope":"two complete sample-style executable builds, not the actual PnP programs or a clean OpenCV build",
            "status":"incomplete","check_only":a.check_only,"jobs":a.jobs,"native_machine":native,"compiler_machine":machine(Path(cc)),
            "source_sha256":{f.name:sha(f) for f in src.iterdir() if f.is_file()},"arms":{},"trials":[],"pairs":[]}
    if not a.check_only: result["power"]=power_policy()
    def save(): (out/"result.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    def run(tag,cmd,cwd):
        result["stage"]=tag;save()
        with (out/(tag+".log")).open("xb") as f:
            start=time.perf_counter_ns();subprocess.run(cmd,cwd=cwd,stdout=f,stderr=subprocess.STDOUT,check=True)
            return (time.perf_counter_ns()-start)/1e9
    def logged(tree):
        f=tree/".ninja_log"
        return Counter(tuple(v) for v in log_rows(f)) if f.exists() else Counter()
    def delta(tree,before):return Counter(v[3].replace("\\","/") for v in (logged(tree)-before).elements())
    def outputs(tree):
        res={t:subprocess.check_output([str(tree/(t+".exe"))],cwd=tree).decode().strip() for t in targets}
        if res!=reference:raise ValueError("Wrong numerical output from one or both independent clients")
        return res
    stable=None
    for arm in "AB":
        tree=out/arm;shared=arm=="B"
        run(arm+"-configure",[cm,"-S",str(src),"-B",str(tree),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON","-DCMAKE_CXX_COMPILER:FILEPATH="+cc,"-DCMAKE_MAKE_PROGRAM:FILEPATH="+nj,
            "-DOpenCV_DIR:PATH="+str(opencv),"-DSHARE_HELPER_OBJECTS="+("ON" if shared else "OFF")],out)
        dll=Path((tree/"world-path.txt").read_text().strip()).resolve(strict=True)
        if not dll.name.startswith("opencv_world") or dll.suffix.lower()!=".dll":raise ValueError("Wrong selected world DLL")
        shutil.copyfile(dll,tree/dll.name)
        seen,sig=graph(tree,src,targets,owner,helpers,mains,shared)
        if stable is None:stable=(sig,sha(dll))
        if (sig,sha(tree/dll.name))!=stable:raise ValueError("Original source flags or staged DLL differ")
        before=logged(tree);run(arm+"-prepare",[nj,"-C",str(tree),f"-j{a.jobs}",*exes],tree)
        work=[*seen.values(),*exes]
        if delta(tree,before)!=Counter(work):raise ValueError("Unexpected additional or missing sample build action")
        links={}
        for t in targets:
            expect=[seen[t,mains[t]],*[seen[owner if shared else t,h] for h in helpers]]
            links[t]=link_objects(nj,tree,t+".exe",expect,out/(arm+"-"+t+"-link.txt"))
            if machine(tree/(t+".exe"))!=machine(dll) or not a.check_only and machine(tree/(t+".exe"))!=native:
                raise ValueError("Unexpected executable or DLL architecture")
        result["arms"][arm]={"outputs":work,"object_count":len(seen),"queries":links,"references":outputs(tree),
                            "dll":dll.name,"dll_sha256":sha(dll),"target_machine":machine(dll)}
        save()
    def trial(arm,kind):
        tree=out/arm;info=result["arms"][arm]
        for rel in info["outputs"]:
            f=(tree/rel).resolve(strict=True);f.relative_to(tree)
            if f.suffix.lower() not in (".exe",".obj"): raise ValueError("Not an owned sample output")
            f.unlink()
        if not a.check_only and power_policy()!=result["power"]: raise ValueError("Power context changed before sample")
        before=logged(tree);tag=f"{len(result['trials'])+1:03d}-{arm}"
        elapsed=run(tag,[nj,"-C",str(tree),f"-j{a.jobs}",*exes],tree)
        if not a.check_only and power_policy()!=result["power"]: raise ValueError("Power context changed during sample")
        added=list((logged(tree)-before).elements())
        if Counter(v[3].replace("\\","/") for v in added)!=Counter(info["outputs"]) or outputs(tree)!=reference or sha(tree/info["dll"])!=info["dll_sha256"]:
            raise ValueError("Wrong paid rebuild or executable behavior")
        if any(len(v)!=5 or int(v[1])<int(v[0]) for v in added):raise ValueError("Unexpected native action record")
        actions=out/(tag+"-actions.tsv")
        actions.write_text("\n".join("\t".join(v) for v in added)+"\n",encoding="utf-8")
        result["trials"].append({"arm":arm,"kind":kind,"seconds":elapsed if kind=="measured" else None,
                                 "actions_sha256":sha(actions),"output_hashes":{n:sha(tree/n) for n in info["outputs"]}})
        save();return elapsed
    for arm in "AB":trial(arm,"warmup")
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for order in orders:
                x,y=[trial(v,"measured") for v in order]
                result["pairs"].append({"block":block,"order":order,"seconds":[x,y],"difference":y-x if order=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={o:[v["difference"] for v in result["pairs"] if v["order"]==o] for o in orders}
        ab,ba=[statistics.median(gaps[o]) for o in ("AB","BA")];noise=max(map(abs,gaps["AA"]))
        result["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,
                          "max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    result["status"]="checked_without_timing" if a.check_only else "complete";save()
    print(result.get("screen","Both paid object graphs and independent public clients passed without timing."))


if __name__=="__main__":main()
