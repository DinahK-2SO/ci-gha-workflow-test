"""Screen one guarded protobuf header against original, already dependent, ordinary real sources."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess

from prefix_order import emit, first_difference
from run import argv, sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","build","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    root,tree=(v.resolve(strict=True) for v in (a.source,a.build))
    out=a.output.resolve()
    if (os.name!="nt" or any(os.getenv(v) for v in ("CL","_CL_","CFLAGS","CXXFLAGS")) or
            any(v==out or v in out.parents for v in (root,tree,Path(__file__).resolve().parent))):
        p.error("Use a Windows developer shell without compiler overrides and a separate new output directory.")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    vendor="3rdparty/protobuf/src"
    pin=git("rev-parse","HEAD")
    subtree=git("rev-parse","HEAD:"+vendor)
    if subtree!="fe822b6eaff32aa99d11bd6438eef7f9dfe10ee5" or git("status","--porcelain"):
        raise ValueError("This screen requires the clean pinned bundled protobuf sources")
    header=root/vendor/"google/protobuf/stubs/stringpiece.h"
    cfg=dict(re.findall(r"^([A-Za-z0-9_]+):[^=\n]+=(.*)$",(tree/"CMakeCache.txt").read_text(
        encoding="utf-8-sig"),re.M))
    if cfg["CMAKE_GENERATOR"]!="Ninja" or Path(cfg["CMAKE_HOME_DIRECTORY"]).resolve()!=root:
        raise ValueError("Expected this source root's Ninja graph")
    db=tree/"compile_commands.json"
    db_hash=sha(db)
    entries={}
    signatures=Counter()
    for e in json.loads(db.read_text(encoding="utf-8-sig")):
        cwd=Path(e["directory"]).resolve()
        obj=(cwd/e["output"]).resolve().relative_to(tree).as_posix()
        if "/CMakeFiles/libprotobuf.dir/" not in "/"+obj:
            continue
        file=(cwd/e["file"]).resolve(strict=True)
        name=file.relative_to(root).as_posix()
        args=argv(e)
        source_args=[i for i,v in enumerate(args) if v.replace("\\","/").casefold()==file.as_posix().casefold()]
        if (len(source_args)!=1 or name in entries or cwd!=tree or not (tree/obj).is_file() or
                not name.startswith(vendor+"/") or any(v[:3].lower() in ("/fi","-fi","/yu","-yu","/yc","-yc")
                                                      or v=="-include-pch" for v in args)):
            raise ValueError("Missing or unexpected vendor source command: "+name)
        args=[v for v in args if v not in ("/c","-c") and not v.startswith(("/Fo","-Fo","/Fd","-Fd"))]
        sig=tuple(v for v in args if v.replace("\\","/").casefold()!=file.as_posix().casefold())
        entries[name]=(sig,args,obj)
        signatures[sig]+=1
    sizes=signatures.most_common()
    if not sizes or (len(sizes)>1 and sizes[0][1]==sizes[1][1]):
        raise ValueError("Cannot identify one ordinary complete command family")
    ordinary=sizes[0][0]
    cc=Path(ordinary[0]).resolve(strict=True)
    if cc.name.lower()!="clang-cl.exe":
        raise ValueError("Expected original clang-cl commands")
    out.mkdir(parents=True,exist_ok=False)
    j={"status":"incomplete","scope":"textual order screen only; no binary or time decision","pin":pin,
       "vendor_tree":subtree,"header_sha256":sha(header),"compiler_sha256":sha(cc),"db_sha256":db_hash,
       "family_sizes":[n for _,n in sizes],"files":{}}
    def save():
        (out/"result.json").write_text(json.dumps(j,indent=2)+"\n",encoding="utf-8")
    save()
    for name,(sig,args,obj) in entries.items():
        text=subprocess.check_output([cfg["CMAKE_MAKE_PROGRAM"],"-C",str(tree),"-t","deps",obj],text=True)
        lines=text.splitlines()
        if not lines or not re.fullmatch(re.escape(obj)+r": #deps \d+, deps mtime \d+ \(VALID\)",lines[0].replace("\\","/")):
            raise ValueError("Expected a valid original dependency record for "+name)
        needs=header.as_posix().casefold() in {v.strip().replace("\\","/").casefold() for v in lines[1:]}
        row={"source_sha256":sha(root/name),"ordinary":sig==ordinary,"already_depends":needs}
        j["files"][name]=row
        if sig==ordinary and needs:
            cmd=[args[0],"/EP","/clang:-fminimize-whitespace",*args[1:]]
            original,oa=emit(cmd,tree)
            forced,ob=emit([cmd[0],"/FI"+str(header),*cmd[1:]],tree)
            repeat,oc=emit(cmd,tree)
            row.update(original=oa,forced=ob,repeat=oc,stable=original==repeat and oa==oc,
                       equal=original==forced and oa==ob)
            if original!=forced:
                row["first_difference_offset"]=first_difference(original,forced)
        save()
    if git("rev-parse","HEAD")!=pin or git("status","--porcelain") or sha(db)!=db_hash:
        raise ValueError("Source or graph changed during the screen")
    screened=[v for v in j["files"].values() if "equal" in v]
    if not screened:
        raise ValueError("No compatible original consumers")
    j.update(status="complete",screened=len(screened),stable=sum(v["stable"] for v in screened),
             equal=sum(v["stable"] and v["equal"] for v in screened))
    save()
    print(f"{len(entries)} original members; ordinary family {sizes[0][1]}; "
          f"{len(screened)} original consumers screened; {j['stable']} stable; {j['equal']} equivalent.")


if __name__=="__main__":
    main()
