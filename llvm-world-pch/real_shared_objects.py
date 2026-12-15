"""Verify and time a complete real pair of tutorial executables sharing only originally identical helper objects."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

from product_graph import canonical_object
from real_group import power_policy
from run import argv, log_rows, machine, os_machine, sha
from shared_objects import helper_signature


TARGETS=("example_tutorial_pnp_registration","example_tutorial_pnp_detection")
OBJECT_TARGET="example_tutorial_pnp_objects"
FOLDER="samples/cpp/tutorial_code/calib3d/real_time_pose_estimation/src/"
HELPERS={FOLDER+n+".cpp" for n in ("ModelRegistration","Mesh","Model","PnPProblem","Utils","RobustMatcher")}
MAINS={t:FOLDER+("main_registration.cpp" if t==TARGETS[0] else "main_detection.cpp") for t in TARGETS}
CHANGE="samples/cpp/tutorial_code/calib3d/real_time_pose_estimation/CMakeLists.txt"


def read(path):return json.loads(path.read_text(encoding="utf-8-sig"))


def cache(tree):
    return dict(re.findall(r"^(\w+):[^=\n]+=(.*)$",(tree/"CMakeCache.txt").read_text(encoding="utf-8-sig"),re.M))


def coff_body(path):
    data=bytearray(path.read_bytes()); off=8 if data[:4]==b"\x00\x00\xff\xff" else 4
    if len(data)<56:raise ValueError("Invalid native object")
    data[off:off+4]=bytes(4)
    return hashlib.sha256(data).hexdigest()


def commands(tree,root,shared):
    unchanged,objects,families={},{},{}
    def norm(v):
        v=v.replace("\\","/")
        for path,tag in ((root,"<source>"),(tree,"<build>")):
            v=re.sub(re.escape(path.as_posix())+r'(?=/|$|[";])',tag,v,flags=re.I)
        return v
    for e in read(tree/"compile_commands.json"):
        cwd=Path(e["directory"])
        file=(cwd/e["file"]).resolve()
        obj=(cwd/e["output"]).resolve().relative_to(tree).as_posix()
        owner,=re.findall(r"(?:^|/)CMakeFiles/([^/]+)\.dir/",obj)
        args=argv(e);canonical=canonical_object(obj,file,root)
        rel=file.relative_to(root).as_posix() if root in file.parents else ""
        key=(owner,norm(file.as_posix()),canonical)
        clean=[]
        i=0
        while i<len(args):
            v=args[i];i+=1
            if v[:3].lower() in ("/fo","-fo"):
                separate=len(v)==3
                if separate:
                    if i>=len(args):raise ValueError("Missing resource/compiler output argument")
                    dest=Path(args[i]);i+=1
                else:dest=Path(v[3:])
                if (cwd/dest).resolve()!=tree/obj:raise ValueError("Object flag differs from the original output")
                path=("<build>/" if dest.is_absolute() else "")+canonical
                if separate:clean.extend([v,path])
                else:clean.append(v[:3]+path)
            else:clean.append(norm(v))
        if cwd.resolve()!=tree:raise ValueError("Unexpected working directory")
        if owner in (*TARGETS,OBJECT_TARGET):
            if rel not in HELPERS|set(MAINS.values()) or (owner,rel) in objects:raise ValueError("Unexpected tutorial source")
            idx,=[i for i,v in enumerate(clean) if v.casefold()==norm(file.as_posix()).casefold()]
            sig=helper_signature(clean,idx,tree,obj)
            if any(v[:3].lower() in ("/yu","-yu","/yc","-yc") or v=="-include-pch" for v in sig):
                raise ValueError("An unexpected PCH would confound object ownership")
            if rel in families and families[rel]!=sig:raise ValueError("Different flags across original owners")
            families[rel]=sig;objects[owner,rel]=obj
            if rel in HELPERS:continue
        if key in unchanged:raise ValueError("Duplicate original compiler action")
        unchanged[key]=clean
    expected={(t,MAINS[t]) for t in TARGETS}|{(t,n) for t in ((OBJECT_TARGET,) if shared else TARGETS) for n in HELPERS}
    if objects.keys()!=expected:raise ValueError("Whole two-target source population differs")
    return unchanged,objects,families


def imported_graph(tree,root,objects,shared):
    reply=tree/".cmake/api/v1/reply";ix=read(sorted(reply.glob("index-*.json"))[-1])
    model=read(reply/ix["reply"]["codemodel-v2"]["jsonFile"])
    cfg,=[x for x in model["configurations"] if x["name"]=="Release"]
    programs={}; kinds={}; ids={x["name"]:x for x in cfg["targets"]}
    if (OBJECT_TARGET in ids)!=shared:raise ValueError("Unexpected File API helper target")
    for t in (*TARGETS,*((OBJECT_TARGET,) if shared else ())):
        node=read(reply/ids[t]["jsonFile"]);kinds[t]=node["type"]
        if node["type"]!=("OBJECT_LIBRARY" if t==OBJECT_TARGET else "EXECUTABLE"):
            raise ValueError("Wrong tutorial product kind")
        members={(root/x["path"]).resolve() for x in node["sources"] if "compileGroupIndex" in x}
        if members!={root/n for owner,n in objects if owner==t}:raise ValueError("File API and compiler action membership disagree")
        if t in TARGETS:
            exe,=[x["path"] for x in node["artifacts"] if x["path"].lower().endswith(".exe")]
            programs[t]=(tree/exe).resolve().relative_to(tree).as_posix()
    world=read(reply/ids["opencv_world"]["jsonFile"])
    dll,=[x["path"] for x in world["artifacts"] if x["path"].lower().endswith(".dll")]
    return programs,dll,kinds


def link_rule(nj,tree,root,target,objects,shared,out):
    query=subprocess.check_output([nj,"-C",str(tree),"-t","query",target],text=True)
    rule,=re.findall(r"^  input: (\S*EXECUTABLE_LINKER\S*)$",query,re.M)
    entries=json.loads(subprocess.check_output([nj,"-C",str(tree),"-t","compdb","-x",rule]))
    e,=[v for v in entries if Path(v["output"]).as_posix()==target]
    wrapper=re.fullmatch(r'(?:"[^"]*\\cmd\.exe"|[^"]*?\\cmd\.exe)\s+/C\s+"cd \. && (.+) && cd \."',e["command"],re.I|re.S)
    if not wrapper or "&&" in wrapper[1] or "||" in wrapper[1]:raise ValueError("Unrecognized original link wrapper")
    words=argv({"command":wrapper[1]})
    if Path(words[0]).name.lower()!="cmake.exe" or words[1:3]!=["-E","vs_link_exe"] or words.count("--")!=1:
        raise ValueError("Missing original CMake executable link")
    link=words[words.index("--")+1:]
    output,=[v[5:] for v in link if v[:5].lower()=="/out:"]
    if Path(link[0]).name.lower() not in ("lld-link.exe","link.exe") or (tree/output).resolve()!=tree/target:
        raise ValueError("Wrong actual linker or output")
    name=Path(target).stem
    expected=[(name,MAINS[name]),*[(OBJECT_TARGET if shared else name,n) for n in HELPERS]]
    by_path={(tree/objects[k]).resolve():k[1] for k in expected}
    found=[];other=[]
    for v in link:
        if v.lower().endswith(".obj") and not v.startswith(("/","-")):
            path=(tree/v).resolve(strict=True)
            if path not in by_path:raise ValueError("Unaccounted real link object: "+v)
            found.append(by_path[path])
        else:
            normalized=v.replace("\\","/")
            for d,tag in ((root,"<source>"),(tree,"<build>")):
                normalized=re.sub(re.escape(d.as_posix())+r'(?=/|$|[";])',tag,normalized,flags=re.I)
            other.append(normalized)
    if Counter(found)!=Counter(by_path.values()) or not any(v.lower().endswith(".lib") and "opencv_world" in v for v in other):
        raise ValueError("A helper, main or world import library is missing")
    (out/(name+"-inputs.txt")).write_text(query,encoding="utf-8")
    return {"rule":rule,"ordered_objects":found,"other_arguments":other,"wrapper_arguments":words[:words.index("--")+1],
            "expanded_command_sha256":hashlib.sha256(e["command"].encode()).hexdigest()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("a","b","reduction","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("parent","child"):p.add_argument("--"+k,required=True)
    p.add_argument("--jobs",type=int,default=4);p.add_argument("--check-only",action="store_true")
    a=p.parse_args()
    trees={k:v.resolve(strict=True) for k,v in (("A",a.a),("B",a.b))}
    out=a.output.resolve()
    reduced=read(a.reduction)
    if (os.name!="nt" or not 1<=a.jobs<=8 or trees["A"]==trees["B"] or reduced["status"]!="complete" or
            reduced["check_only"] or not reduced["screen"]["cleared"] or len(reduced["trials"])!=20 or
            any(not t.get("actions_sha256") for t in reduced["trials"]) or any(os.getenv(v) for v in
            ("CL","_CL_","CFLAGS","CXXFLAGS","LINK","_LINK_"))):p.error("Use a passing durable native reduction and independent Windows trees.")
    if any(v==out or v in out.parents for v in (*trees.values(),Path(__file__).resolve().parent)):p.error("Use a new private result root")
    out.mkdir(parents=True,exist_ok=False)
    native=os_machine();raw,roots={},{}
    report={"scope":"actual two tutorial executable targets, all original helper implementations and links; not a clean OpenCV default target",
            "status":"incomplete","check_only":a.check_only,"parent":a.parent,"child":a.child,"native_machine":native,
            "jobs":a.jobs,"reduction_sha256":sha(a.reduction),"arms":{},"trials":[],"pairs":[]}
    if not a.check_only:report["power"]=power_policy()
    def save():(out/"result.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    def root_check(root,pin):
        git=lambda *c:subprocess.check_output(["git","--no-optional-locks","-C",str(root),*c],text=True).strip()
        if git("status","--porcelain") or git("rev-parse","HEAD")!=pin:raise ValueError("Wrong or modified product root")
        if pin==a.child and (git("rev-list","--parents","-n","1",pin).split()!=[pin,a.parent] or
                             git("diff","--name-only",a.parent,pin).splitlines()!=[CHANGE]):
            raise ValueError("Expected the direct single tutorial-build-file child")
    for arm,tree in trees.items():
        shared=arm=="B";cfg=cache(tree);root=Path(cfg["CMAKE_HOME_DIRECTORY"]).resolve(strict=True);roots[arm]=root
        root_check(root,a.child if shared else a.parent)
        if cfg["CMAKE_GENERATOR"]!="Ninja" or cfg["CMAKE_BUILD_TYPE"]!="Release" or Path(cfg["CMAKE_CXX_COMPILER"]).name.lower()!="clang-cl.exe":
            raise ValueError("Wrong configured native graph")
        cc=Path(cfg["CMAKE_CXX_COMPILER"]).resolve(strict=True)
        if not a.check_only and machine(cc)!=native:raise ValueError("Real clocks require native compiler")
        folder=out/arm;folder.mkdir()
        table,objs,flags=commands(tree,root,shared);programs,dll,kinds=imported_graph(tree,root,objs,shared)
        links={t:link_rule(cfg["CMAKE_MAKE_PROGRAM"],tree,root,exe,objs,shared,folder) for t,exe in programs.items()}
        members={t:{n:v for (owner,n),v in objs.items() if owner==t} for t in kinds}
        if not shared and any(coff_body(tree/objs[t,n])!=coff_body(tree/objs[TARGETS[0],n]) for t in TARGETS for n in HELPERS):
            raise ValueError("The original per-owner helper contents are not actually identical")
        if any(not (tree/x).is_file() for x in (*objs.values(),*programs.values(),dll)) or any(
                machine(tree/x)!=machine(tree/dll) or not a.check_only and machine(tree/x)!=native for x in programs.values()):
            raise ValueError("The native product inputs were not prepared")
        report["arms"][arm]={"tree":str(tree),"source_root":str(root),"compiler_sha256":sha(cc),
                             "database_sha256":sha(tree/"compile_commands.json"),"members":members,"programs":programs,
                             "world":dll,"world_sha256":sha(tree/dll),"links":links,
                             "outputs":[*objs.values(),*programs.values()],"ninja":cfg["CMAKE_MAKE_PROGRAM"],
                             "target_kinds":kinds,"original_outside_helpers":len(table)}
        raw[arm]=(table,flags)
        save()
    if raw["A"]!=raw["B"] or report["arms"]["A"]["compiler_sha256"]!=report["arms"]["B"]["compiler_sha256"]:
        raise ValueError("Original source/target commands differ outside the six ownership substitutions")
    for t in TARGETS:
        l,r=[report["arms"][k]["links"][t] for k in "AB"]
        if (l["other_arguments"]!=r["other_arguments"] or l["wrapper_arguments"]!=r["wrapper_arguments"] or
                [n for n in l["ordered_objects"] if n in HELPERS]!=[n for n in r["ordered_objects"] if n in HELPERS]):
            raise ValueError("Original executable link options or libraries changed: "+t)
    report["source_sha256"]={n:sha(roots["A"]/n) for n in HELPERS|set(MAINS.values())}
    if any(sha(roots["B"]/n)!=h for n,h in report["source_sha256"].items()):raise ValueError("Tutorial source bytes differ")
    def trial(arm,kind):
        tree=trees[arm];info=report["arms"][arm]
        for rel in info["outputs"]:
            f=(tree/rel).resolve(strict=True);f.relative_to(tree)
            if f.suffix.lower() not in (".obj",".exe"):raise ValueError("Unexpected owned sample output")
            f.unlink()
        if not a.check_only and power_policy()!=report["power"]:raise ValueError("Power policy changed before sample")
        log=tree/".ninja_log";before=Counter(tuple(v) for v in log_rows(log))
        tag=f"{len(report['trials'])+1:03d}-{arm}"
        report["stage"]=tag;save()
        with (out/(tag+".log")).open("xb") as f:
            start=time.perf_counter_ns()
            subprocess.run([info["ninja"],"-C",str(tree),f"-j{a.jobs}",*info["programs"].values()],
                           stdout=f,stderr=subprocess.STDOUT,check=True)
            elapsed=(time.perf_counter_ns()-start)/1e9
        if not a.check_only and power_policy()!=report["power"]:raise ValueError("Power policy changed during sample")
        added=list((Counter(tuple(v) for v in log_rows(log))-before).elements())
        if Counter(v[3].replace("\\","/") for v in added)!=Counter(info["outputs"]) or any(len(v)!=5 or int(v[1])<int(v[0]) for v in added):
            raise ValueError("Actual rebuild included an unexpected action or omitted a real object/link")
        action_file=out/(tag+"-actions.tsv");action_file.write_text("\n".join("\t".join(v) for v in added)+"\n",encoding="utf-8")
        report["trials"].append({"arm":arm,"kind":kind,"seconds":elapsed if kind=="measured" else None,
              "actions_sha256":sha(action_file),"output_hashes":{v:sha(tree/v) for v in info["outputs"]}})
        save();return elapsed
    for arm in "AB":trial(arm,"warmup")
    if not a.check_only:
        orders=["AB","AA","BA"]
        for block in (1,2,3):
            for order in orders:
                x,y=[trial(v,"measured") for v in order]
                report["pairs"].append({"block":block,"order":order,"seconds":[x,y],"difference":y-x if order=="BA" else x-y})
            orders=orders[1:]+orders[:1]
        gaps={o:[v["difference"] for v in report["pairs"] if v["order"]==o] for o in orders}
        ab,ba=[statistics.median(gaps[o]) for o in ("AB","BA")];noise=max(map(abs,gaps["AA"]))
        report["screen"]={"median_A_minus_B_AB_s":ab,"median_A_minus_B_BA_s":ba,
                          "max_abs_AA_s":noise,"cleared":min(ab,ba)>noise}
    for arm,tree in trees.items():
        root_check(roots[arm],a.parent if arm=="A" else a.child);info=report["arms"][arm]
        if sha(tree/info["world"])!=info["world_sha256"] or sha(tree/"compile_commands.json")!=info["database_sha256"]:
            raise ValueError("A prerequisite DLL or graph changed during the tutorial comparison")
    report["status"]="checked_without_timing" if a.check_only else "complete";save()
    print(report.get("screen","Both actual complete tutorial program graphs and warmup outputs checked; no timing."))


if __name__=="__main__":main()
