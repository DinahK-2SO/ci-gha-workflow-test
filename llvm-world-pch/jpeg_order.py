"""Screen a bundled JPEG private C header without merging precision variants or changing SIMD, source or flags."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess

from prefix_order import digest, emit, first_difference
from run import argv, sha


OWNERS={"libjpeg-turbo":8,"jpeg12-static":12,"jpeg16-static":16}


def inventory(build,root):
    cache=dict(re.findall(r"^(\w+):[^=\n]+=(.*)$",(build/"CMakeCache.txt").read_text(encoding="utf-8-sig"),re.M))
    if (Path(cache["CMAKE_HOME_DIRECTORY"]).resolve()!=root or cache["CMAKE_GENERATOR"]!="Ninja" or
            cache["CMAKE_BUILD_TYPE"]!="Release" or Path(cache["CMAKE_C_COMPILER"]).name.lower()!="clang-cl.exe"):
        raise ValueError("Expected the matching Release Ninja/clang-cl product")
    load=lambda f:json.loads(f.read_text(encoding="utf-8-sig"))
    reply=build/".cmake/api/v1/reply";ix=load(sorted(reply.glob("index-*.json"))[-1])
    model=load(reply/ix["reply"]["codemodel-v2"]["jsonFile"])
    cfg,=[x for x in model["configurations"] if x["name"]=="Release"]
    nodes={x["name"]:load(reply/x["jsonFile"]) for x in cfg["targets"] if x["name"] in OWNERS}
    if set(nodes)!=OWNERS.keys():raise ValueError("Bundled precision-specific targets are missing")
    expected={}
    for owner,n in nodes.items():
        if n["type"]!=("STATIC_LIBRARY" if owner=="libjpeg-turbo" else "OBJECT_LIBRARY"):raise ValueError("Wrong target type")
        for u in n["sources"]:
            if "compileGroupIndex" not in u:continue
            file=(root/u["path"]).resolve(strict=True)
            if file.suffix.lower()==".c":
                if n["compileGroups"][u["compileGroupIndex"]]["language"]!="C":raise ValueError("Precision worker is not original C")
                expected[owner,file]=True
    archive,=[v["path"] for v in nodes["libjpeg-turbo"]["artifacts"] if v["path"].endswith(".lib")]
    q=subprocess.check_output([cache["CMAKE_MAKE_PROGRAM"],"-C",str(build),"-t","query",archive],text=True)
    if not re.search(r"^  input: \S*STATIC_LIBRARY_LINKER\S*$",q,re.M):raise ValueError("Missing complete original archive link")
    native=[(build/l.strip()).resolve(strict=True) for l in q.split("  outputs:",1)[0].splitlines()
            if l.startswith("    ") and not l.strip().startswith("|") and l.strip().lower().endswith(".obj")]
    if len(set(native))!=len(native) or not native:raise ValueError("Unexpected empty or duplicate physical archive object")
    db=build/"compile_commands.json";entries={};tables={};others={}
    for e in load(db):
        cwd=Path(e["directory"]);obj=(cwd/e["output"]).resolve()
        if obj not in native:continue
        rel=obj.relative_to(build).as_posix()
        owner,=re.findall(r"(?:^|/)CMakeFiles/([^/]+)\.dir/",rel)
        file=(cwd/e["file"]).resolve(strict=True)
        if (owner,file) not in expected:
            others[rel]={"owner":owner,"object_sha256":sha(obj)};continue
        args=argv(e);source,=[i for i,v in enumerate(args) if v.replace("\\","/").casefold()==file.as_posix().casefold()]
        fo,=[v[3:] for v in args if v[:3].lower() in ("/fo","-fo")]
        if (cwd/fo).resolve()!=obj or cwd.resolve()!=build or (owner,file) in entries:raise ValueError("Unexpected original compile action")
        fmt=[v[2:] for v in args if re.match(r"^[-/]DBITS_IN_JSAMPLE(?:=|$)",v)]
        if fmt!=([] if OWNERS[owner]==8 else ["BITS_IN_JSAMPLE="+str(OWNERS[owner])]):
            raise ValueError("Unexpected original sample precision")
        if any(v[:3].lower() in ("/yu","-yu","/yc","-yc","/fi","-fi") or v in ("-include","-include-pch") for v in args):
            raise ValueError("The original precision worker already has a forced include or PCH")
        sig=[v for i,v in enumerate(args) if i!=source and v[:3].lower() not in ("/fo","-fo","/fd","-fd")]
        txt=file.read_text(encoding="utf-8-sig");txt=re.sub(r"/\*.*?\*/|//[^\n]*","",txt,flags=re.S)
        opening=[v.strip() for v in txt.splitlines() if v.strip()][:2]
        tables[rel]={"owner":owner,"precision":OWNERS[owner],"source":file.relative_to(root).as_posix(),"source_sha256":sha(file),
                     "object_sha256":sha(obj),"signature_sha256":digest(json.dumps(sig,separators=(",",":")).encode()),"opening":opening}
        entries[owner,file]=(args,rel)
    if set(entries)!=set(expected):raise ValueError("Not every original precision worker is an actual archive input")
    for obj in native:
        rel=obj.relative_to(build).as_posix()
        if rel not in tables and rel not in others:others[rel]={"owner":"non-compile-database input","object_sha256":sha(obj)}
    if set(tables)&set(others) or len(tables)+len(others)!=len(native):raise ValueError("Incomplete paid archive inventory")
    return cache,entries,{"archive":archive,"archive_sha256":sha(build/archive),"database_sha256":sha(db),
                          "archive_query_sha256":digest(q.encode()),"precision_workers":tables,"other_archive_inputs":others}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","build","output"):p.add_argument("--"+k,required=True,type=Path)
    p.add_argument("--pin",required=True);p.add_argument("--inventory-only",action="store_true")
    a=p.parse_args();root=a.source.resolve(strict=True);build=a.build.resolve(strict=True);out=a.output.resolve()
    if (os.name!="nt" or any(os.getenv(v) for v in ("CL","_CL_","CFLAGS","CXXFLAGS")) or
            any(v==out or v in out.parents for v in (root,build,Path(__file__).resolve().parent))):
        p.error("Use a clean Windows developer shell and a separate new output")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
    if git("rev-parse","HEAD")!=a.pin or git("status","--porcelain"):raise ValueError("Wrong or modified OpenCV source")
    cfg,entries,graph=inventory(build,root)
    header=root/"3rdparty/libjpeg-turbo/src/jinclude.h"
    private=build/"3rdparty/libjpeg-turbo"
    if not re.search(r"#ifndef BITS_IN_JSAMPLE\s+#define BITS_IN_JSAMPLE\s+8\s+#endif",(private/"jconfig.h").read_text()):
        raise ValueError("Unexpected configured default precision")
    r={"status":"incomplete","scope":"original complete archive ownership and direct first-header textual screen, no clock",
       "pin":a.pin,"vendor_tree":git("rev-parse","HEAD:3rdparty/libjpeg-turbo"),"header_sha256":sha(header),
       "configuration":{n:sha(private/n) for n in ("jconfig.h","jconfigint.h")},"compiler_sha256":sha(Path(cfg["CMAKE_C_COMPILER"])),
       **graph,"order":{}}
    out.mkdir(parents=True,exist_ok=False)
    def save():(out/"result.json").write_text(json.dumps(r,indent=2)+"\n",encoding="utf-8")
    save()
    if not a.inventory_only:
        for (owner,file),(args,rel) in entries.items():
            opts=[v for v in args[1:] if v not in ("/c","-c") and v[:3].lower() not in ("/fo","-fo","/fd","-fd")]
            obs={}
            for kind,flags in (("text",["/clang:-fminimize-whitespace"]),("macros",["/clang:-dM"])):
                opt=[args[0],"/EP",*flags,*opts]
                base,first=emit(opt,build);forced,after=emit([opt[0],"/FI"+str(header),*opt[1:]],build)
                repeat,last=emit(opt,build)
                if base!=repeat or first!=last or not base.strip():raise ValueError("Unstable or empty unchanged preprocessing: "+rel)
                equal=base==forced
                obs[kind]={"original":first,"forced":after,"stable_repeat":last==first,"same_text":equal,
                           "same_diagnostics":first["diagnostics_sha256"]==after["diagnostics_sha256"],
                           "first_difference_offset":None if equal else first_difference(base,forced)}
                if kind=="macros":
                    versions=[re.findall(rb"^#define BITS_IN_JSAMPLE ([0-9]+)\s*$",v,re.M) for v in (base,forced)]
                    if any(s!=[str(OWNERS[owner]).encode()] and not (OWNERS[owner]==8 and not s) for s in versions):
                        raise ValueError("Macro control does not show the configured precision")
                    obs[kind]["precision_macros"]=[int(s[0]) if s else None for s in versions]
            r["order"][rel]=obs
        if any(sha(root/v["source"])!=v["source_sha256"] for v in graph["precision_workers"].values()):
            raise ValueError("Original source changed")
    if sha(build/"compile_commands.json")!=graph["database_sha256"] or sha(build/graph["archive"])!=graph["archive_sha256"] or git("status","--porcelain"):
        raise ValueError("Build or pinned source changed during inspection")
    r["status"]="inventory_only" if a.inventory_only else "screened";save()
    print("Original C precision groups:",dict(Counter(v["precision"] for v in graph["precision_workers"].values())),
          "other archive objects:",len(graph["other_archive_inputs"]),"order-tested:",len(r["order"]))


if __name__=="__main__":
    main()
