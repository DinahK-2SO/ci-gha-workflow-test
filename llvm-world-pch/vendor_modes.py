"""Reconfigure an isolated product graph to verify explicit, source-specific and restored PCH settings."""

import argparse
import json
from pathlib import Path
import re
import subprocess

from run import argv, sha, without_prefix


def include_spelling(args):
    normalized=[]
    switches=("-imsvc","-I","/I")
    for i,v in enumerate(args):
        prefix=next((k for k in switches if v.startswith(k) and re.match(r"^[A-Za-z]:[\\/]",v[len(k):])),None)
        if prefix or (i and args[i-1] in switches and re.match(r"^[A-Za-z]:[\\/]",v)):
            v=v.replace("\\","/")
        normalized.append(v)
    return normalized


def graph(tree, source, names, expected, probe):
    pch, creators, originals = {t:set() for t in ("world","hb")},{},{}
    db=tree/"compile_commands.json"
    for e in json.loads(db.read_text(encoding="utf-8-sig")):
        cwd=Path(e["directory"])
        obj=(cwd/e["output"]).resolve().relative_to(tree).as_posix()
        file=(cwd/e["file"]).resolve()
        args=argv(e)
        owner=next((k for k,t in (("hb","libharfbuzz"),("world","opencv_world"))
                    if "/CMakeFiles/"+t+".dir/" in "/"+obj),None)
        if owner and file.name=="cmake_pch.cxx":
            def value(flag):
                path,=[v[3:] for v in args if v[:3].lower() in ("/"+flag,"-"+flag)
                       and Path(v[3:]).name.startswith("cmake_pch.")]
                return (cwd/path).resolve()
            header,prefix=value("yc"),value("fp")
            wanted=source/("3rdparty/harfbuzz/src/hb.hh" if owner=="hb" else "modules/world/src/stl_pch.hpp")
            if (owner in creators or value("fi")!=header or prefix.suffix!=".pch" or
                    wanted.as_posix().casefold() not in header.read_text().replace("\\","/").casefold()):
                raise ValueError("Missing or duplicate private creator: "+obj)
            creators[owner]=(header,prefix)
            continue
        clean,extra=without_prefix(args) if owner else (args,[])
        key=(str(file),obj)
        if key in originals:
            raise ValueError("Duplicate original compile action")
        if owner=="hb":
            rel=file.relative_to(source).as_posix()
            if rel not in names:
                raise ValueError("Unexpected vendor input: "+rel)
        if extra:
            hdr,=[v[3:] for v in extra if v[:3].lower() in ("/yu","-yu")]
            forced,=[v[3:] for v in extra if v[:3].lower() in ("/fi","-fi")]
            pchfile,=[v[3:] for v in extra if v[:3].lower() in ("/fp","-fp")]
            if (cwd/hdr).resolve()!=(cwd/forced).resolve():
                raise ValueError("Source does not force its PCH header")
            pch[owner].add((key,(cwd/hdr).resolve(),(cwd/pchfile).resolve()))
        marker="-DHB_PCH_TEST_LOCAL=1"
        if (marker in clean)!=(probe and owner=="hb" and rel.endswith("/hb-common.cc")):
            raise ValueError("Unexpected source-specific diagnostic definition")
        originals[key]=include_spelling([v for v in clean if v!=marker])
    for k,users in pch.items():
        if users and ({(hdr,p) for _,hdr,p in users}!={creators.get(k)}) or bool(users)!=(k in creators):
            raise ValueError("Wrong creator or prefix consumption")
    vendor={Path(key[0]).relative_to(source).as_posix() for key,_,_ in pch["hb"]}
    if vendor!=expected or {Path(k[0]).relative_to(source).as_posix() for k in originals
                             if "/CMakeFiles/libharfbuzz.dir/" in "/"+k[1]}!=names:
        raise ValueError("Wrong complete vendor population or source opt-outs")
    return originals, {k:{key for key,_,_ in v} for k,v in pch.items()},sha(db)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","manifest","definitions","output"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--cmake",default="cmake")
    a=p.parse_args()
    src,out=a.source.resolve(strict=True),a.output.resolve()
    package=Path(__file__).resolve().parent
    if any(v==out or v in out.parents for v in (src,package)):
        p.error("Use a new private build root outside the sources.")
    git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(src),*c],text=True).strip()
    mf=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    pin=git("rev-parse","HEAD")
    if git("rev-parse","HEAD^")!=mf["pin"] or git("status","--porcelain"):
        raise ValueError("Expected the clean product child of the manifest parent")
    names={v["source"] for g in ("included","excluded") for v in mf[g]}
    if any(sha(src/v["source"])!=v["sha256"] for g in ("included","excluded") for v in mf[g]):
        raise ValueError("The vendor sources differ")
    opts=json.loads(a.definitions.read_text(encoding="utf-8-sig"))
    if not all(re.fullmatch(r"-D\w+(?::\w+)?=.*",v) for v in opts):
        raise ValueError("Expected only approved CMake definitions")
    chain="CMAKE_PROJECT_OpenCV_INCLUDE"
    prior=[v.split("=",1)[1] for v in opts if v.split("=",1)[0].split(":")[0]=="-D"+chain]
    filtered={"CMAKE_BUILD_TYPE","CMAKE_INSTALL_PREFIX",chain,"ENABLE_PRECOMPILED_HEADERS",
              "CMAKE_DISABLE_PRECOMPILE_HEADERS","OPENCV_SKIP_CMAKE_BUILTIN_PCH"}
    opts=[v for v in opts if v.split("=",1)[0].split(":")[0][2:] not in filtered]
    if len(prior)>1:
        raise ValueError("Multiple prior project hooks")
    out.mkdir(parents=True,exist_ok=False)
    tree=out/"tree"
    controls={n for n in names if n.endswith(("/hb-common.cc","/hb-buffer.cc"))}
    if len(controls)!=2:
        raise ValueError("Missing file-specific controls")
    ref,world=None,None
    modes={}
    for mode in ("on","source-opt-out","option-off","cmake-off","builtin-off","debug","restored"):
        active=mode in ("on","source-opt-out","restored")
        expect=names-controls if mode=="source-opt-out" else names if active else set()
        flags=[*opts,"-DCMAKE_INSTALL_PREFIX:PATH="+str(tree/"install"),
               "-DCMAKE_BUILD_TYPE="+("Debug" if mode=="debug" else "Release"),
               "-DENABLE_PRECOMPILED_HEADERS="+("OFF" if mode=="option-off" else "ON"),
               "-DCMAKE_DISABLE_PRECOMPILE_HEADERS="+("ON" if mode=="cmake-off" else "OFF"),
               "-DOPENCV_SKIP_CMAKE_BUILTIN_PCH="+("ON" if mode=="builtin-off" else "OFF"),
               "-D"+chain+":FILEPATH="+(str(package/"vendor_mode_controls.cmake") if mode=="source-opt-out" else next(iter(prior),""))]
        if mode=="source-opt-out" and prior:
            flags.append("-DVENDOR_PRIOR_PROJECT_INCLUDE:FILEPATH="+prior[0])
        with (out/(mode+".log")).open("x",encoding="utf-8") as log:
            subprocess.run([a.cmake,"-S",str(src),"-B",str(tree),"-G","Ninja",*flags],
                           stdout=log,stderr=subprocess.STDOUT,check=True)
        orig,users,digest=graph(tree,src,names,expect,mode=="source-opt-out")
        if mode=="on":
            ref,world=orig,users["world"]
            if not world:
                raise ValueError("The existing world parent PCH is not active")
        if mode!="debug" and (orig!=ref or users["world"]!=(world if active else set())):
            changed=[{"key":k,"before":ref.get(k),"after":orig.get(k)} for k in sorted(ref.keys()|orig.keys())
                     if ref.get(k)!=orig.get(k)]
            difference={"mode":mode,"commands":changed,"world_difference":sorted(
                users["world"]^(world if active else set()))}
            (out/"differences.json").write_text(json.dumps(difference,indent=2)+"\n",encoding="utf-8")
            raise ValueError(f"{mode}: {len(changed)} changed original commands; see differences.json")
        modes[mode]={"hb_users":len(users["hb"]),"world_users":len(users["world"]),
                     "original_commands":len(orig),"db_sha256":digest}
    if git("status","--porcelain") or git("rev-parse","HEAD")!=pin:
        raise ValueError("The source changed across graph controls")
    (out/"modes.json").write_text(json.dumps({"pin":pin,"status":"verified","modes":modes},indent=2)+"\n")
    print("Explicit opt-outs, source overrides, Debug scope and restored Release graphs verified.")


if __name__=="__main__":
    main()
