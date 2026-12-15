"""Pay for independent precision-local C prefixes, the complete reduced archive and its typed consumer."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

from jpeg_order import inventory
from real_group import power_policy
from run import argv, log_rows, machine, os_machine, sha, without_prefix


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","build","order","output"):p.add_argument("--"+k,required=True,type=Path)
    p.add_argument("--check-only",action="store_true");p.add_argument("--jobs",type=int,default=4)
    a=p.parse_args();root=a.source.resolve(strict=True);build=a.build.resolve(strict=True);out=a.output.resolve()
    package=Path(__file__).resolve().parent;src=package/"jpeg-mini"
    if os.name!="nt" or not 1<=a.jobs<=8 or any(os.getenv(v) for v in ("CL","_CL_","CFLAGS","LINK","_LINK_")) or any(
            v==out or v in out.parents for v in (root,build,package)):p.error("Use a clean matching developer shell and a separate output")
    load=lambda f:json.loads(f.read_text(encoding="utf-8-sig"))
    o=load(a.order);cfg,entries,g=inventory(build,root)
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    if (o["status"]!="screened" or git("rev-parse","HEAD")!=o["pin"] or git("status","--porcelain") or
            any(o[k]!=v for k,v in g.items())):raise ValueError("The frozen source-order evidence no longer matches the original graph")
    cm,nj,cc=[cfg[k] for k in ("CMAKE_COMMAND","CMAKE_MAKE_PROGRAM","CMAKE_C_COMPILER")]
    native=os_machine();header=root/"3rdparty/libjpeg-turbo/src/jinclude.h"
    if sha(header)!=o["header_sha256"] or sha(Path(cc))!=o["compiler_sha256"] or not a.check_only and machine(Path(cc))!=native:
        raise ValueError("Wrong bundled header or compiler; alternate targets are functional-only")
    common=None;preambles={12:[],16:[]}
    for (owner,file),(args,obj) in sorted(entries.items(),key=lambda x:x[0][1].as_posix()):
        v=g["precision_workers"][obj];bits=v["precision"]
        if bits not in preambles:continue
        if any(not (h["stable_repeat"] and h["same_text"] and h["same_diagnostics"]) for h in o["order"][obj].values()):
            raise ValueError("An included worker failed the source-order gate")
        flags=[w for w in args[1:] if w not in ("/c","-c","--","-DBITS_IN_JSAMPLE="+str(bits),"/DBITS_IN_JSAMPLE="+str(bits))
               and w[:3].lower() not in ("/fo","-fo","/fd","-fd") and w.replace("\\","/").casefold()!=file.as_posix().casefold()]
        if common is not None and flags!=common:raise ValueError("High precision workers differ beyond the single precision definition")
        common=flags
        prefix=v["opening"]
        if prefix[0]=='#include "jinclude.h"':preambles[bits].append("0")
        elif prefix==["#define JPEG_INTERNALS",'#include "jinclude.h"']:preambles[bits].append("1")
        else:raise ValueError("Unknown actual leading directives")
    counts={n:len(v) for n,v in preambles.items()}
    if not all(counts.values()) or not common or "/O2" not in common:raise ValueError("Expected complete optimized C families")
    sums=[sum((((1<<(n-2))+1)*(i+1)+17*i)%(1<<n) for i in range(1,counts[n]+1)) for n in (12,16)]
    reference=f"12-bit sum {sums[0]}; 16-bit sum {sums[1]}"
    out.mkdir(parents=True,exist_ok=False)
    j={"status":"incomplete","scope":"two reduced precision families, archive and consumer; not real JPEG sources or a complete OpenCV build",
       "pin":o["pin"],"order_sha256":sha(a.order),"check_only":a.check_only,"jobs":a.jobs,"native_machine":native,
       "compiler_machine":machine(Path(cc)),"original_common_options":common,"counts":counts,"reference":reference,
       "inputs":{f.name:sha(f) for f in src.iterdir() if f.is_file()},"arms":{},"trials":[],"pairs":[]}
    if not a.check_only:j["power"]=power_policy()
    def save():(out/"result.json").write_text(json.dumps(j,indent=2)+"\n",encoding="utf-8")
    def run(tag,cmd):
        j["stage"]=tag;save()
        with (out/(tag+".log")).open("xb") as log:
            start=time.perf_counter_ns();subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
            return (time.perf_counter_ns()-start)/1e9
    def logged(t):
        f=t/".ninja_log";return Counter(tuple(v) for v in log_rows(f)) if f.exists() else Counter()
    def result(t):
        raw=subprocess.check_output([str(t/"precision_check.exe")],cwd=t,timeout=30).decode().strip()
        if raw!=reference:raise ValueError("Mixed or incorrect sample values in linked precision result")
        return raw
    tables={}
    for arm in "AB":
        t=out/arm;on=arm=="B"
        run(arm+"-configure",[cm,"-S",str(src),"-B",str(t),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_C_COMPILER:FILEPATH="+cc,"-DCMAKE_MAKE_PROGRAM:FILEPATH="+nj,"-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            "-DCMAKE_C_FLAGS:STRING="+subprocess.list2cmdline(common),"-DCMAKE_C_FLAGS_RELEASE:STRING=",
            "-DPRIVATE_JPEG_HEADER:FILEPATH="+str(header),"-DUSE_PRECISION_PCH="+("ON" if on else "OFF"),
            *["-DPREAMBLES_"+str(n)+"="+";".join(v) for n,v in preambles.items()]])
        creators={};users={};objs=[];table={};code={}
        for e in load(t/"compile_commands.json"):
            cwd=Path(e["directory"]);f=(cwd/e["file"]).resolve(strict=True);obj=(cwd/e["output"]).resolve().relative_to(t).as_posix()
            owner,=re.findall(r"(?:^|/)CMakeFiles/([^/]+)\.dir/",obj);args=argv(e);objs.append(obj)
            def sw(s):
                w,=[v[3:] for v in args if v[:3].lower() in ("/"+s,"-"+s) and Path(v[3:]).name.startswith("cmake_pch.")]
                return (t/w).resolve().relative_to(t).as_posix()
            if not any(args[i:i+len(common)]==common for i in range(len(args))):raise ValueError("The original shared compiler options were not retained")
            if owner not in ("precision_12","precision_16","precision_check"):raise ValueError("Unexpected reduced target")
            bits=None if owner=="precision_check" else int(owner.rsplit("_",1)[1])
            defs=[x[2:] for x in args if x.startswith(("-DBITS_IN_JSAMPLE=","/DBITS_IN_JSAMPLE="))]
            if defs!=([] if bits is None else ["BITS_IN_JSAMPLE="+str(bits)]):raise ValueError("Wrong sample precision")
            if f.name=="cmake_pch.c":
                h=sw("yc")
                if not on or not bits or bits in creators or sw("fi")!=h or header.as_posix().lower() not in (t/h).read_text().replace("\\","/").lower():
                    raise ValueError("Wrong original precision creator")
                creators[bits]=(obj,h,sw("fp"));continue
            clean,extra=without_prefix(args)
            if bool(extra)!=(on and bits is not None):raise ValueError("Unexpected precision prefix scope")
            if extra:
                if sw("fi")!=sw("yu"):raise ValueError("Wrong consumer header")
                users[f.name]=(bits,sw("yu"),sw("fp"))
            if (bits is None and f!=src/"check.c" or bits is not None and not re.fullmatch("worker_"+str(bits)+r"_\d+\.c",f.name)
                    or f.name in table):raise ValueError("Wrong or repeated worker")
            table[f.name]=[w.replace("\\","/").replace(t.as_posix(),"<build>") for w in clean]
            code[f.name]=sha(f)
        if (len(table)!=sum(counts.values())+1 or set(creators)!=(set(counts) if on else set()) or
                any(creators[n][1:]!=(h,pch) for n,h,pch in users.values()) or len(users)!=(sum(counts.values()) if on else 0)):
            raise ValueError("Incomplete precision ownership")
        tables[arm]=(table,code)
        exe="precision_check.exe";archive="precision_workers.lib";outputs=[*objs,archive,exe]
        before=logged(t);run(arm+"-prepare",[nj,"-C",str(t),f"-j{a.jobs}",exe])
        delta=Counter(v[3].replace("\\","/") for v in (logged(t)-before).elements());sides=[v[2] for v in creators.values()]
        if (set(delta)-set(outputs)-set(sides) or any(delta[f]!=1 for f in outputs) or any(v!=1 for v in delta.values()) or
                any(not (t/f).is_file() for f in sides) or not a.check_only and machine(t/exe)!=native):
            raise ValueError("Unexpected prepared native graph or architecture")
        link=subprocess.check_output([nj,"-C",str(t),"-t","query",archive],text=True)
        archive_objs=[(t/v.strip()).resolve().relative_to(t).as_posix() for v in link.split("  outputs:",1)[0].splitlines()
                      if v.startswith("    ") and not v.strip().startswith("|") and v.strip().lower().endswith(".obj")]
        if Counter(archive_objs)!=Counter(v for v in objs if "precision_check.dir/" not in v):raise ValueError("Missing or extra reduced archive input")
        j["arms"][arm]={"creators":creators,"objects":objs,"outputs":[*outputs,*sides],"actions":dict(delta),
                        "machine":machine(t/exe),"value":result(t),"worker_sha256":code};save()
    if tables["A"]!=tables["B"]:raise ValueError("Non-prefix arguments or reduced source bytes differ")
    def trial(arm,kind):
        t=out/arm;z=j["arms"][arm]
        for rel in z["outputs"]:
            f=(t/rel).resolve(strict=True);f.relative_to(t)
            if f.suffix.lower() not in (".exe",".obj",".pch",".lib"):raise ValueError("Not an owned reduced output")
            f.unlink()
        if not a.check_only and power_policy()!=j["power"]:raise ValueError("Power context changed before sample")
        before=logged(t);tag=f"{len(j['trials'])+1:03d}-{arm}"
        elapsed=run(tag,[nj,"-C",str(t),f"-j{a.jobs}","precision_check.exe"])
        if not a.check_only and power_policy()!=j["power"]:raise ValueError("Power context changed during sample")
        added=list((logged(t)-before).elements())
        if Counter(v[3].replace("\\","/") for v in added)!=Counter(z["actions"]) or any(len(v)!=5 or int(v[1])<int(v[0]) for v in added):
            raise ValueError("Wrong or missing paid precision action")
        f=out/(tag+"-actions.tsv");f.write_text("\n".join("\t".join(v) for v in added)+"\n",encoding="utf-8")
        j["trials"].append({"arm":arm,"kind":kind,"seconds":elapsed if kind=="measured" else None,"actions_sha256":sha(f),
                            "outputs":{v:sha(t/v) for v in z["outputs"]},"value":result(t)});save();return elapsed
    for arm in "AB":trial(arm,"warmup")
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for o1 in orders:
                x,y=[trial(v,"measured") for v in o1]
                j["pairs"].append({"block":block,"order":o1,"seconds":[x,y],"difference":y-x if o1=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={o1:[v["difference"] for v in j["pairs"] if v["order"]==o1] for o1 in orders}
        ab,ba=[statistics.median(gaps[o1]) for o1 in ("AB","BA")];noise=max(map(abs,gaps["AA"]))
        j["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,"max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    j["status"]="checked_without_timing" if a.check_only else "complete";save();print(j.get("screen","Both typed reduced graphs verified."))


if __name__=="__main__":
    main()
