"""Replay the exact CI build step through Git Bash/native CMake, not GitHub or HOBL."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts" / "msbuild"))
from prepare_ci_action import main as extract_step
BASE = "afa917aafe3f8f8ac90692c6f32ca7c803e3c9af"
MERGE = "f89005471180ccd28824b27e991dfcdc876926aa"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(argv, env=None, cwd=None, timeout=150):
    return subprocess.run(argv, env=env, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout, encoding="utf-8", errors="replace")


def checked(argv, **kwargs):
    r = run(argv, **kwargs)
    require(r.returncode == 0, f"{argv[0]} exited {r.returncode}: {r.stdout[-1400:]}")
    return r.stdout


def matrix(worktree, bash, out):
    import yaml
    path = worktree / ".github" / "workflows" / "OCV-PR-Windows.yaml"
    workflow = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=yaml.BaseLoader)
    job = workflow["jobs"]["Windows"]
    script = workflow["jobs"]["branch_eval"]["steps"][0]["run"]
    select, = [s for s in job["steps"] if s.get("name") == "Select build generator"]
    require('"${{ matrix.config.use_sccache }}" = "true"' in select["run"]
            and 'echo "BUILD_GENERATOR=Ninja" >> "$GITHUB_ENV"' in select["run"]
            and 'echo "BUILD_GENERATOR=${{ matrix.config.vs }}" >> "$GITHUB_ENV"' in select["run"],
            "unrecognized generator selection")
    consumers = [s for s in job["steps"] if s.get("uses") == "./configure-and-build"]
    require(len(consumers) == 2 and all(s["with"]["generator"] == "${{ env.BUILD_GENERATOR }}" for s in consumers),
            "caller no longer passes selected generator")
    result = {}
    for mode in ("fast", "delta", "full"):
        statements = script.replace("${{ github.event.repository.name == 'ci-gha-workflow' }}", "true")
        for flag in ("fast", "delta"):
            statements = statements.replace("${{ inputs." + flag + " }}", str(mode == flag).lower())
        statements = statements.replace("${{ github.base_ref }}", "main")
        require("${{" not in statements, "unhandled matrix expression")
        output = out / (mode + "-matrix.txt")
        env = dict(os.environ, GITHUB_OUTPUT=output.as_posix())
        checked([str(bash), "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", statements], env=env)
        config, = [v.partition("=")[2] for v in output.read_text().splitlines() if v.startswith("configurations=")]
        result[mode] = [{"arch": r["arch"], "generator": "Ninja" if r["use_sccache"] else r["vs"],
                         "compat_only": r.get("compat_only", False)} for r in json.loads(config)]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base","merge","out","cmake","bash","vs2019","vs2022","ninja"):
        parser.add_argument("--"+name, type=Path, required=True)
    opt = parser.parse_args()
    for key in vars(opt):
        setattr(opt, key, getattr(opt, key).resolve())
    require(os.name == "nt", "requires native Windows")
    for tree, pin in ((opt.base,BASE),(opt.merge,MERGE)):
        require(checked(["git","-C",str(tree),"rev-parse","HEAD"]).strip() == pin, "checkout not pinned")
    out = opt.out.resolve()
    require(all(not out.is_relative_to(p.resolve()) for p in (opt.base,opt.merge,HERE.parent)),
            "choose a work directory outside the package and both action checkouts")
    out.mkdir(parents=True,exist_ok=False)
    env = os.environ.copy()
    # Do not inherit settings that could select another compiler, cache, budget, or shell init.
    for k in ("CL","_CL_","CFLAGS","CXXFLAGS","CMAKE_BUILD_PARALLEL_LEVEL","CMAKE_GENERATOR",
              "MSYS2_ARG_CONV_EXCL","BASH_ENV","cfg","OCV_GENERATOR","OCV_BUILD_DIR"):
        require(not env.get(k), f"remove ambient {k} before replay")
    roots = matrix(opt.merge, opt.bash, out)
    env["PATH"] = str(opt.cmake.resolve().parent) + os.pathsep + str(opt.ninja.resolve().parent) + os.pathsep + env["PATH"]
    pwsh = shutil.which("pwsh",path=env["PATH"])
    require(pwsh, "PowerShell 7 needed")
    cpus = checked([pwsh,"-NoLogo","-NoProfile","-NonInteractive","-Command","[Environment]::ProcessorCount"],env=env).strip()
    require(re.fullmatch(r"[1-9]\d*",cpus), "invalid available processor count")
    cfgs = [("vs19-win32","Visual Studio 16 2019","Win32",opt.vs2019),
            ("vs19-x64","Visual Studio 16 2019","x64",opt.vs2019),
            ("vs22-x64","Visual Studio 17 2022","x64",opt.vs2022),
            ("ninja","Ninja","x64",None)]
    results = []
    for ident, gen, arch, instance in cfgs:
        wd = out / ident
        wd.mkdir()
        bname = "build area" if gen == "Ninja" else "build-contrib"
        build = wd / bname
        args = [str(opt.cmake),"-S",str(HERE),"-B",str(build),"-G",gen,"-DCMAKE_BUILD_TYPE=Release"]
        if instance:
            args += ["-A",arch,"-DCMAKE_GENERATOR_INSTANCE="+str(instance)]
        else:
            args += ["-DCMAKE_MAKE_PROGRAM="+str(opt.ninja)]
        checked(args,env=env)
        cases = [("main","8","real"),("merge","8","real")]
        if ident == "vs19-x64":
            cases += [("merge",None,"real"),("merge","8","fail-detection"),
                      ("merge","0","real"),("merge","8","fail-compile")]
        for idx,(variant,level,control) in enumerate(cases):
            fail_pwsh = control == "fail-detection"
            if control == "fail-compile":
                checked(args + ["-DPROBE_REJECT_BUILD=ON"],env=env)
            tree,pin = (opt.base,BASE) if variant == "main" else (opt.merge,MERGE)
            case = wd / f"{idx}-{variant}"
            extract_step(["--ci-root",str(tree),"--ci-commit",pin,
                     "--workdir",str(wd),"--builddir",bname,"--output",str(case),"--condition",
                     "baseline" if variant == "main" else "fixed"])
            data=json.loads((case/"prepared-step.json").read_text())
            checked([str(opt.cmake),"--build",str(build),"--config","Release","--target","clean"],env=env)
            for stamp in ("value.delivery.txt","probe.delivery.txt"):
                (build/stamp).unlink(missing_ok=True)
            product = build / ("Release/probe.exe" if instance else "probe.exe")
            require(not product.exists(), "clean left test executable")
            shellenv=dict(env, RUNNER_OS="Windows", **data["environment"])
            if level is not None:
                shellenv["CMAKE_BUILD_PARALLEL_LEVEL"] = level
            if fail_pwsh:
                # Supply just a failing detector command in Bash. CMake, MSBuild and compiler are real.
                init=case/"fallback.bash"
                init.write_text("pwsh() { return 1; }\n",encoding="ascii")
                shellenv["BASH_ENV"]=init.as_posix()
            script=case/"build-step.sh"
            result=run([str(opt.bash),"--noprofile","--norc","-e","-o","pipefail",script.as_posix()],cwd=wd,env=shellenv)
            (case/"shell.log").write_text(result.stdout,encoding="utf-8")
            traced = [l for l in result.stdout.splitlines() if l.startswith("+ cmake --build ")]
            versions = {}
            row=dict(variant=variant, configuration=ident, level=level, control=control,
                     step_sha256=data["extracted_build_step_sha256"],exit=result.returncode)
            if level == "0":
                require(result.returncode == 2 and not traced and not product.exists()
                        and "positive decimal integer" in result.stdout, "invalid budget was not rejected before build")
                results.append(row)
                continue
            if control == "fail-compile":
                captured = (build/"log.txt").read_text(encoding="utf-8-sig", errors="replace")
                require(result.returncode != 0 and len(traced) == 1 and not product.exists()
                        and "CI_ROUTE_INTENTIONAL_FAILURE" in captured, "tee masked the real compiler failure")
                row.update(command=traced[0], compiler_error_in_build_log=True)
                results.append(row)
                continue
            require(result.returncode == 0 and len(traced) == 1, f"build failed or missing command: {case}")
            require(product.is_file() and checked([str(product)],env=env).strip()=="73", "unexpected product")
            tuned = bool(instance and variant=="merge" and level is not None)
            budget = (level if fail_pwsh else cpus) if tuned else None
            argv = traced[0]
            if tuned:
                require(f"--parallel {budget} --" in argv and "/p:MultiProcCL=true" in argv and
                        f"/p:MultiProcMaxCount={budget}" in argv, "project/compiler budgets differ")
            else:
                require("--parallel" not in argv and "/p:" not in argv, "plain build received native tuning")
            if fail_pwsh:
                require("::warning::Could not determine" in result.stdout, "no visible fallback warning")
            if instance:
                for target in ("value","probe"):
                    parts=(build/(target+".delivery.txt")).read_text(encoding="utf-8-sig").strip().split("|")
                    require(len(parts)==6 and parts[:2]==[arch,"Release"],f"wrong native target {target}: {parts}")
                    if tuned:
                        require([v.lower() for v in parts[2:]]==["true",budget,"true","true"],
                                f"native properties did not arrive: {parts}")
                    else:
                        require(parts[2].lower() != "true" and parts[4].lower() != "true",
                                f"untuned case enabled shared scheduling: {parts}")
                    versions[target]=parts[2:]
            row.update(command=argv, native_properties=versions, product=73)
            results.append(row)
    report=dict(base=BASE,merge=MERGE,processor_count=int(cpus),matrix=roots,cases=results)
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(f"Checked {len(results)} build routes; see {out/'report.json'}")


if __name__ == "__main__":
    main()
