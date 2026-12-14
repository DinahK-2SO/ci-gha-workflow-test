"""Verify exactly one per-source warning exception with an already-created private clang-cl PCH."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess

from real_group import power_policy
from run import argv, log_rows, machine, os_machine, sha, without_prefix


SUPPRESS="-Wno-inconsistent-missing-override"
REQUIRE="-Werror=inconsistent-missing-override"


def diagnostics(args,cwd,original,witness,out,tag):
    if args.count(SUPPRESS)!=1: raise ValueError("Expected the original source's one warning exception")
    i,=[i for i,v in enumerate(args) if v.replace("\\","/").casefold()==original.as_posix().casefold()]
    proof={}
    for keep in (True,False):
        name=tag+("-suppressed" if keep else "-required")
        obj=out/(name+".obj")
        cmd=[]
        for n,v in enumerate(args):
            if n==i: cmd.append(str(witness))
            elif v==SUPPRESS:
                cmd.extend(([REQUIRE,SUPPRESS] if keep else [REQUIRE]) if REQUIRE not in args else ([SUPPRESS] if keep else []))
            elif v[:3].lower() in ("/fo","-fo"): cmd.append(v[:3]+str(obj))
            elif v[:3].lower() in ("/fd","-fd"): cmd.append(v[:3]+str(obj.with_suffix(".pdb")))
            elif v.startswith(("-clang:-MF","/clang:-MF")): cmd.append(v[:10]+str(obj.with_suffix(".d")))
            elif v.startswith(("-clang:-MT","/clang:-MT")): cmd.append(v[:10]+str(obj))
            else: cmd.append(v)
        if cmd.count(REQUIRE)!=1 or (keep and cmd.index(REQUIRE)>cmd.index(SUPPRESS)):
            raise ValueError("The diagnostic severity is not controlled before its source-specific exception")
        proc=subprocess.run(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        log=out/(name+".log");log.write_bytes(proc.stdout)
        errors=[v for v in proc.stdout.decode("utf-8",errors="replace").splitlines() if re.search(r"\b(?:fatal )?error:",v)]
        if keep:
            if proc.returncode or not obj.is_file() or errors: raise ValueError("Original warning policy failed: "+str(log))
        elif not proc.returncode or len(errors)!=1 or "inconsistent-missing-override" not in errors[0] or obj.exists():
            raise ValueError("Did not observe only the required override diagnostic: "+str(log))
        proof[name]={"exit":proc.returncode,"log_sha256":sha(log)}
    return proof


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--compiler",default=os.getenv("CXX") or "clang-cl")
    p.add_argument("--cmake",default="cmake")
    p.add_argument("--ninja",default="ninja")
    p.add_argument("--check-only",action="store_true")
    a=p.parse_args()
    package=Path(__file__).resolve().parent
    src=package/"warning-reuse";out=a.output.resolve()
    if os.name!="nt" or out==package or package in out.parents or any(os.getenv(v) for v in ("CL","_CL_","CXXFLAGS","LINK","_LINK_")):
        p.error("Use a Windows developer shell without compiler overrides and a separate fresh output root")
    cc,cm,nj=[shutil.which(v) for v in (a.compiler,a.cmake,a.ninja)]
    if not all((cc,cm,nj)) or Path(cc).name.casefold()!="clang-cl.exe": p.error("Expected clang-cl, CMake and Ninja")
    native=os_machine()
    if not a.check_only and machine(Path(cc))!=native: p.error("Non-native compilers are functional-only")
    out.mkdir(parents=True,exist_ok=False)
    report={"scope":"one incremental warning-specific reduced source with a PCH already present in both arms",
            "status":"incomplete","check_only":a.check_only,"native_machine":native,"compiler_machine":machine(Path(cc)),
            "version":subprocess.check_output([cc,"--version"],text=True),"arms":{},"pairs":[]}
    if not a.check_only: report["power"]=power_policy()
    def save(): (out/"result.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    def run(label,cmd,cwd):
        report["stage"]=label;save()
        with (out/(label+".log")).open("xb") as f: subprocess.run(cmd,cwd=cwd,stdout=f,stderr=subprocess.STDOUT,check=True)
    def pch(args,kind):
        name,=[v[3:] for v in args if v[:3].lower() in ("/"+kind,"-"+kind) and Path(v[3:]).name.startswith("cmake_pch.")]
        return (tree/name).resolve().relative_to(tree).as_posix()
    tables={}; expected=b"message(2)=22; message(-4)=34"
    for arm in "AB":
        tree=out/arm
        run(arm+"-configure",[cm,"-S",str(src),"-B",str(tree),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON","-DCMAKE_CXX_COMPILER:FILEPATH="+cc,"-DCMAKE_MAKE_PROGRAM:FILEPATH="+nj,
            "-DUSE_EXISTING_PREFIX="+("ON" if arm=="B" else "OFF")],out)
        run(arm+"-build",[nj,"-C",str(tree),"-j1","warning_check.exe"],out)
        exe=tree/"warning_check.exe"
        if not a.check_only and machine(exe)!=native: raise ValueError("A runnable emulated target is functional-only")
        if subprocess.check_output([str(exe)],cwd=tree).strip()!=expected: raise ValueError("Wrong linked reference")
        cmdtable={};objects={};users={};creator=None
        for e in json.loads((tree/"compile_commands.json").read_text(encoding="utf-8-sig")):
            cwd=Path(e["directory"])
            file=(cwd/e["file"]).resolve(strict=True)
            obj=(cwd/e["output"]).resolve(strict=True).relative_to(tree).as_posix()
            args=argv(e)
            if cwd!=tree:raise ValueError("Unexpected compiler working directory")
            if file.name=="cmake_pch.cxx":
                if creator or SUPPRESS in args or REQUIRE not in args:raise ValueError("Source warning leaked into PCH creation")
                header=pch(args,"yc");side=pch(args,"fp")
                wrapper=tree/header
                inc=re.findall(r'^\s*#\s*include\s*"([^"]+)"',wrapper.read_text(encoding="utf-8-sig"),re.M)
                if pch(args,"fi")!=header or [(wrapper.parent/v).resolve(strict=True) for v in inc]!=[package/"stl.hpp"]:
                    raise ValueError("Wrong ordinary private prefix")
                creator=(obj,header,side)
                continue
            name=file.name
            if name not in ("ordinary.cpp","messages.cpp","main.cpp") or file.parent!=src or name in objects:
                raise ValueError("Unexpected fixture source")
            if args.count(SUPPRESS)!=int(name=="messages.cpp") or args.count(REQUIRE)!=int(name!="main.cpp"):
                raise ValueError("The wrong source received the warning setting")
            clean,extra=without_prefix(args)
            if bool(extra)!=(name=="ordinary.cpp" or (name=="messages.cpp" and arm=="B")):raise ValueError("Wrong original PCH scope")
            if extra:
                hdr=pch(extra,"yu")
                if pch(extra,"fi")!=hdr:raise ValueError("Unexpected forced prefix")
                users[name]=(hdr,pch(extra,"fp"))
            objects[name]=obj
            cmdtable[name]=[v.replace("\\","/").replace(tree.as_posix(),"<build>") for v in clean]
            if name=="messages.cpp": worker_args=args
        if len(objects)!=3 or creator is None or set(users.values())!={creator[1:]}:
            raise ValueError("Missing or incompatible original sources/creator")
        proof=diagnostics(worker_args,tree,src/"messages.cpp",src/"witness.cpp",out,arm)
        blob=tree/creator[2]
        if not blob.stat().st_size:raise ValueError("Empty retained PCH")
        report["arms"][arm]={"objects":objects,"creator":creator,"users":users,"pch_sha256":sha(blob),
            "creator_obj_sha256":sha(tree/creator[0]),"diagnostics":proof,"target_machine":machine(exe),"output":expected.decode()}
        tables[arm]=cmdtable
        save()
    if tables["A"]!=tables["B"]: raise ValueError("Original non-PCH compile arguments differ")
    def trial(arm,tag):
        tree=out/arm;info=report["arms"][arm]
        obj=info["objects"]["messages.cpp"]
        log=tree/".ninja_log";before=Counter(tuple(v) for v in log_rows(log))
        owned=(tree/obj).resolve(strict=True);owned.relative_to(tree)
        if owned.suffix.lower()!=".obj": raise ValueError("Not the owned generated-style object")
        owned.unlink()
        run(tag,[nj,"-C",str(tree),"-j1",obj],tree)
        delta=list((Counter(tuple(v) for v in log_rows(log))-before).elements())
        if len(delta)!=1 or delta[0][3].replace("\\","/")!=obj or not owned.is_file():
            raise ValueError("The marginal worker paid for a different action")
        return (int(delta[0][1])-int(delta[0][0]))/1000
    for arm in "AB":trial(arm,"warm-"+arm)
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for order in orders:
                if power_policy()!=report["power"]:raise ValueError("Power context changed before worker pair")
                x,y=[trial(v,f"{block}-{order}-{i}-{v}") for i,v in enumerate(order)]
                if power_policy()!=report["power"]:raise ValueError("Power context changed during worker pair")
                report["pairs"].append({"block":block,"order":order,"seconds":[x,y],"difference":y-x if order=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={k:[v["difference"] for v in report["pairs"] if v["order"]==k] for k in orders}
        ab,ba=[statistics.median(gaps[k]) for k in ("AB","BA")];noise=max(map(abs,gaps["AA"]))
        report["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,
                          "max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    for arm in "AB":
        tree=out/arm;info=report["arms"][arm];obj=tree/info["objects"]["messages.cpp"];last=sha(obj)
        run(arm+"-relink",[nj,"-C",str(tree),"-j1","warning_check.exe"],tree)
        if (sha(obj)!=last or sha(tree/info["creator"][0])!=info["creator_obj_sha256"] or
                sha(tree/info["creator"][2])!=info["pch_sha256"] or subprocess.check_output([str(tree/"warning_check.exe")],cwd=tree).strip()!=expected):
            raise ValueError("The final original PCH, worker or linked public reference changed")
        info["final_worker_sha256"]=last
    report["status"]="checked_without_timing" if a.check_only else "complete";save()
    print(report.get("screen","Original PCH, source-local warning control and public output verified without timing."))


if __name__=="__main__":
    main()
