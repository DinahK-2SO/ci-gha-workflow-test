"""Verify the bundled TIFF product definition is private to the intended shared Release world graph."""

import argparse
import json
from pathlib import Path
import re
import subprocess

from sdk_archive import graph
from run import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","definitions","output"): p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--cmake",default="cmake")
    a=p.parse_args()
    root=a.source.resolve(strict=True)
    out=a.output.resolve()
    if any(v==out or v in out.parents for v in (root,Path(__file__).resolve().parent)):
        p.error("Use a new private configuration root.")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    pin=git("rev-parse","HEAD")
    if git("status","--porcelain") or git("diff","--name-only","HEAD^","HEAD")!="3rdparty/libtiff/CMakeLists.txt":
        raise ValueError("Expected a clean target-build-file-only product child")
    opts=json.loads(a.definitions.read_text(encoding="utf-8-sig"))
    keys=set()
    for v in opts:
        m=re.fullmatch(r"-D(\w+)(?::\w+)?=(.*)",v)
        if not m or m[1] in keys or m[1] in ("CMAKE_BUILD_TYPE","BUILD_opencv_world","BUILD_SHARED_LIBS","CMAKE_INSTALL_PREFIX"):
            raise ValueError("Supply unique scope definitions; let this tool select configuration and library mode")
        if ("CMAKE_PROJECT" in m[1] or "HOOKS_DIR" in m[1]) and m[2]:
            raise ValueError("Use a normal project graph without an injected treatment hook")
        keys.add(m[1])
    if "ENABLE_PRECOMPILED_HEADERS" not in keys:
        raise ValueError("Reassert the original PCH option explicitly: modular Clang configurations can change its cached default.")
    out.mkdir(parents=True,exist_ok=False)
    tree=out/"tree"
    modes=(("on","Release",True,True),("debug","Debug",True,True),("static","Release",False,True),
           ("modular","Release",True,False),("restored","Release",True,True))
    stock,cohort=None,None
    result={"scope":"separate configuration graphs only, not a timed build","pin":pin,"modes":{}}
    for mode,cfg,shared,world in modes:
        active=cfg=="Release" and shared and world
        flags=[*opts,"-DCMAKE_BUILD_TYPE="+cfg,"-DBUILD_SHARED_LIBS="+("ON" if shared else "OFF"),
               "-DBUILD_opencv_world="+("ON" if world else "OFF"),"-DCMAKE_INSTALL_PREFIX:PATH="+str(tree/"install")]
        with (out/(mode+".log")).open("x",encoding="utf-8") as log:
            subprocess.run([a.cmake,"-S",str(root),"-B",str(tree),"-G","Ninja",*flags],
                           stdout=log,stderr=subprocess.STDOUT,check=True)
        table,members=graph(tree,root,"libtiff",active,"-DWIN32_LEAN_AND_MEAN=1")
        if mode=="on": stock,cohort=table,set(members)
        result["modes"][mode]={"native_inputs":len(members),"target_private_users":len(members) if active else 0,
                               "commands":len(table),"database_sha256":sha(tree/"compile_commands.json")}
        if set(members)!=cohort or (mode=="restored" and table!=stock):
            result.update(status="mismatch",changed_members=sorted(set(members)^cohort),
                changed_commands=[k for k in sorted(table.keys()|stock.keys()) if table.get(k)!=stock.get(k)])
            (out/"result.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
            raise ValueError(f"{mode}: target membership or original Release commands differ; see result.json")
    if git("status","--porcelain") or git("rev-parse","HEAD")!=pin: raise ValueError("Product source changed")
    result["status"]="verified"
    (out/"result.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print("Bundled TIFF definition scope, off modes and restored Release graph verified.")


if __name__=="__main__":
    main()
