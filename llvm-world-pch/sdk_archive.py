"""Rebuild one complete bundled codec with a target-private Windows SDK definition, never global flags."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import time

from real_group import archive_inputs, power_policy, static_archive
from product_graph import canonical_object
from run import argv, log_rows, machine, os_machine, sha


def graph(tree, source, target, treatment, flag):
    rows, members={},{}
    db=tree/"compile_commands.json"
    for e in json.loads(db.read_text(encoding="utf-8-sig")):
        cwd=Path(e["directory"])
        f=(cwd/e["file"]).resolve()
        obj=(cwd/e["output"]).resolve().relative_to(tree).as_posix()
        member=("/CMakeFiles/"+target+".dir/") in "/"+obj
        args=argv(e)
        if cwd!=tree or args.count(flag)!=int(member and treatment):
            raise ValueError("Unexpected SDK definition or working directory: "+obj)
        def norm(v):
            v=v.replace("\\","/")
            for path,tag in ((tree,"<build>"),(source,"<source>")):
                v=re.sub(re.escape(path.as_posix())+r'(?=/|$|[";])',tag,v,flags=re.I)
            return v
        canonical=canonical_object(obj,f,source)
        key=(norm(f.as_posix()),canonical)
        if key in rows:
            raise ValueError("Duplicate original compiler action")
        clean=[]
        for v in args:
            if v==flag: continue
            if canonical!=obj and v[:3].lower() in ("/fo","-fo"):
                dest=Path(v[3:])
                if (cwd/dest).resolve()!=tree/obj: raise ValueError("Compiler output differs from database: "+v)
                clean.append(v[:3]+("<build>/" if dest.is_absolute() else "")+canonical)
            else:
                clean.append(norm(v))
        rows[key]=clean
        if member:
            rel=f.relative_to(source).as_posix()
            if rel in members or f.suffix.lower() not in (".c",".cc",".cxx",".cpp") or f.name.startswith("cmake_pch."):
                raise ValueError("Unexpected codec member: "+rel)
            members[rel]=obj
    if not members:
        raise ValueError("The complete target is absent")
    return rows,members


def sdk_inputs(ninja,tree,objects):
    sdk=(Path(os.environ["WindowsSdkDir"])/"Include").resolve(strict=True).as_posix().casefold()+"/"
    text=subprocess.check_output([ninja,"-C",str(tree),"-t","deps",*objects],text=True)
    result={}
    current=None
    for line in text.splitlines():
        if line.startswith("    "):
            path=line.strip().replace("\\","/").casefold()
            if path.startswith(sdk) and path.rsplit("/",1)[-1] in ("windows.h","winsock.h","ole2.h"):
                result[current].add(path.rsplit("/",1)[-1])
        elif line:
            h=re.fullmatch(r"(.+): #deps \d+, deps mtime \d+ \(VALID\)",line.replace("\\","/"))
            if not h or h[1] not in objects or h[1] in result:
                raise ValueError("Invalid native dependency record: "+line)
            current=h[1]
            result[current]=set()
    if result.keys()!=set(objects):
        raise ValueError("Incomplete native dependency population")
    return {k:sorted(v) for k,v in result.items()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","stock-build","definitions","output"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--target",choices=("libtiff","libpng","libopenjp2"),required=True)
    p.add_argument("--product-source",type=Path,help="clean direct child changing just this bundled target's CMakeLists.txt")
    p.add_argument("--cmake",default="cmake")
    p.add_argument("--jobs",type=int,default=4)
    controls=p.add_mutually_exclusive_group()
    controls.add_argument("--check-only",action="store_true")
    controls.add_argument("--intake-only",action="store_true",help="freeze the complete built stock population without creating or timing another build")
    a=p.parse_args()
    root,stock,defs=(v.resolve(strict=True) for v in (a.source,a.stock_build,a.definitions))
    out=a.output.resolve()
    child=a.product_source.resolve(strict=True) if a.product_source else None
    if child and a.intake_only: p.error("Stock intake does not qualify a product child")
    package=Path(__file__).resolve().parent
    if (os.name!="nt" or not 1<=a.jobs<=8 or any(os.getenv(v) for v in ("CL","_CL_","CFLAGS","CXXFLAGS","LINK","_LINK_"))
            or any(v==out or v in out.parents for v in (root,stock,package,child) if v)):
        p.error("Use a Windows developer shell without ambient flags and a new private output root.")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    pin=git("rev-parse","HEAD")
    vendor={"libtiff":("3rdparty/libtiff","a18530457e454ea079a257903f6fbd706000e012"),
            "libpng":("3rdparty/libpng","d32fdf070305bd93b0c9221afbfba79a77297f81"),
            "libopenjp2":("3rdparty/openjpeg","90276bacc30f0ac8a0fbe436aa15c2a236124e89")}[a.target]
    target_script=vendor[0]+("/openjp2/CMakeLists.txt" if a.target=="libopenjp2" else "/CMakeLists.txt")
    if git("status","--porcelain") or git("rev-parse","HEAD:"+vendor[0])!=vendor[1]:
        raise ValueError("Expected the clean pinned bundled vendor subtree")
    def product_pin():
        gc=lambda *v:subprocess.check_output(["git","--no-optional-locks","-C",str(child),*v],text=True).strip()
        candidate=gc("rev-parse","HEAD")
        if (gc("status","--porcelain") or gc("rev-list","--parents","-n","1",candidate).split()!=[candidate,pin] or
                gc("diff","--name-only",pin,candidate).splitlines()!=[target_script]):
            raise ValueError("Expected an unmodified direct target-build-file-only product child")
        return candidate
    candidate=product_pin() if child else None
    opts=json.loads(defs.read_text(encoding="utf-8-sig"))
    values={}
    for v in opts:
        m=re.fullmatch(r"-D(\w+)(?::\w+)?=(.*)",v)
        if not m or m[1] in values or m[1].startswith("SDK_ARCHIVE_"):
            raise ValueError("Expected unique approved CMake definitions")
        values[m[1]]=m[2]
    native=os_machine()
    nj=str(Path(values["CMAKE_MAKE_PROGRAM"]).resolve(strict=True))
    for lang in ("C","CXX"):
        cc=Path(values["CMAKE_"+lang+"_COMPILER"]).resolve(strict=True)
        if cc.name.lower()!="clang-cl.exe" or machine(cc)!=native:
            raise ValueError("Native clang-cl is required for a real archive")
    cache=dict(re.findall(r"^(\w+):[^=\n]+=(.*)$",(stock/"CMakeCache.txt").read_text(encoding="utf-8-sig"),re.M))
    if (cache["CMAKE_GENERATOR"]!="Ninja" or Path(cache["CMAKE_HOME_DIRECTORY"]).resolve()!=root or
            values["CMAKE_BUILD_TYPE"]!="Release" or values["CMAKE_EXPORT_COMPILE_COMMANDS"].upper()!="ON"):
        raise ValueError("Expected the approved stock Release Ninja graph")
    flag="-DWIN32_LEAN_AND_MEAN=1"
    original,members=graph(stock,root,a.target,False,flag)
    frozen=sdk_inputs(nj,stock,list(members.values()))
    if not any(set(v)=={"windows.h","winsock.h","ole2.h"} for v in frozen.values()):
        raise ValueError("No observed broad SDK consumer in this target")
    out.mkdir(parents=True,exist_ok=False)
    report={"scope":"complete static codec archive, not OpenCV default target or runtime",
            "status":"incomplete","pin":pin,"product_pin":candidate,"target":a.target,"vendor_tree":vendor[1],"jobs":a.jobs,
            "original_actions":len(original),"native_machine":native,"source_sha256":{n:sha(root/n) for n in members},
            "definitions_sha256":sha(defs),"stock_sdk":frozen,"stock_members":members,
            "power":power_policy(),"arms":{},"trials":[],"pairs":[]}
    def save():
        (out/"result.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if a.intake_only:
        lib=static_archive(stock,a.target)
        receipt=archive_inputs(Path(nj),stock,lib,members.values(),[],out/"stock-archive-inputs.log")
        report.update(status="frozen_stock_inputs",scope="actual stock sources, dependencies and archive rule; no timing",
                      stock_archive=lib,stock_archive_membership=receipt,stock_archive_sha256=sha(stock/lib))
        save()
        print(f"{len(members)} original archive members; {sum(set(v)=={'windows.h','winsock.h','ole2.h'} for v in frozen.values())} broad SDK consumers. No build or timing.")
        return
    def run(label,cmd):
        report["stage"]=label
        save()
        with (out/(label+".log")).open("x",encoding="utf-8") as log:
            start=time.perf_counter_ns()
            subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
            elapsed=(time.perf_counter_ns()-start)/1e9
        return elapsed
    cm=shutil.which(a.cmake)
    if not cm: raise ValueError("CMake unavailable")
    for arm in "AB":
        tree=out/arm
        current_root=child if child and arm=="B" else root
        query=tree/".cmake/api/v1/query"
        query.mkdir(parents=True)
        (query/"codemodel-v2").touch()
        chain="CMAKE_PROJECT_OpenCV_INCLUDE"
        flags=[v for v in opts if v.split("=",1)[0].split(":")[0]!="-DCMAKE_INSTALL_PREFIX"
               and not (arm=="B" and not child and v.split("=",1)[0].split(":")[0]=="-D"+chain)]
        flags.append("-DCMAKE_INSTALL_PREFIX:PATH="+str(tree/"install"))
        if arm=="B" and not child:
            flags.extend(["-D"+chain+":FILEPATH="+str(package/"sdk_archive.cmake"),"-DSDK_ARCHIVE_TARGET="+a.target])
            if values.get(chain): flags.append("-DSDK_ARCHIVE_PRIOR_INCLUDE:FILEPATH="+values[chain])
        run(arm+"-configure",[cm,"-S",str(current_root),"-B",str(tree),"-G","Ninja",*flags])
        current,pop=graph(tree,current_root,a.target,arm=="B",flag)
        if current!=original or pop!=members: raise ValueError("Original source/target commands differ beyond the single SDK definition")
        lib=static_archive(tree,a.target)
        run(arm+"-prepare",[nj,"-C",str(tree),f"-j{a.jobs}",lib])
        sdk=sdk_inputs(nj,tree,list(members.values()))
        expected=frozen if arm=="A" else {k:[v for v in names if v=="windows.h"] for k,names in frozen.items()}
        if sdk!=expected: raise ValueError("Real SDK dependencies do not match the preselected boundary")
        receipt=archive_inputs(Path(nj),tree,lib,members.values(),[],out/(arm+"-archive-inputs.log"))
        report["arms"][arm]={"archive":lib,"members":members,"sdk":sdk,"archive_membership":receipt,
                             "database_sha256":sha(tree/"compile_commands.json")}
    def trial(arm,kind):
        info=report["arms"][arm]
        tree=out/arm
        paths=[*members.values(),info["archive"]]
        for n in paths:
            target=(tree/n).resolve(strict=True)
            target.relative_to(tree)
            if target.suffix.lower()!=(".lib" if n==info["archive"] else ".obj"):
                raise ValueError("Unexpected owned output: "+n)
            target.unlink()
        if power_policy()!=report["power"]: raise ValueError("Power policy changed before trial")
        log=tree/".ninja_log"
        before=Counter(tuple(v) for v in log_rows(log))
        tag=f"{len(report['trials'])+1:03d}-{arm}"
        elapsed=run(tag,[nj,"-C",str(tree),f"-j{a.jobs}",info["archive"]])
        if power_policy()!=report["power"]: raise ValueError("Power policy changed during trial")
        added=(Counter(tuple(v) for v in log_rows(log))-before).elements()
        if Counter(v[3].replace("\\","/") for v in added)!=Counter(paths):
            raise ValueError(tag+": unexpected missing or extra native actions")
        hashes={}
        for name,obj in members.items():
            buf=(tree/obj).read_bytes()
            offset=6 if buf[:4]==b"\x00\x00\xff\xff" else 0
            if int.from_bytes(buf[offset:offset+2],"little")!=native: raise ValueError("Non-native codec object")
            hashes[name]=hashlib.sha256(buf).hexdigest()
        with (tree/info["archive"]).open("rb") as f:
            if f.read(8)!=b"!<arch>\n": raise ValueError("Missing complete static archive")
        report["trials"].append({"arm":arm,"kind":kind,"seconds":elapsed if kind=="measured" else None,
                                 "objects":hashes,"archive_sha256":sha(tree/info["archive"])})
        save()
        return elapsed
    for arm in "AB": trial(arm,"warmup")
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for order in orders:
                x,y=[trial(v,"measured") for v in order]
                report["pairs"].append({"block":block,"order":order,"seconds":[x,y],"difference":y-x if order=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={k:[v["difference"] for v in report["pairs"] if v["order"]==k] for k in orders}
        ab,ba=[statistics.median(gaps[k]) for k in ("AB","BA")]
        noise=max(map(abs,gaps["AA"]))
        report["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,
                          "max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    if git("status","--porcelain") or git("rev-parse","HEAD")!=pin or (child and product_pin()!=candidate):
        raise ValueError("Source changed during campaign")
    report["status"]="checked_without_timing" if a.check_only else "complete"
    save()
    print(f"{len(members)} original native members and actual archive checked; "+str(report.get("screen","untimed")))


if __name__=="__main__":
    main()
