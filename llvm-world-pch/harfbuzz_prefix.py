"""Select the literal first-hb.hh sources from OpenCV's pinned bundled shaping library."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def first_include(text):
    text = text.lstrip("\ufeff")
    while True:
        text = text.lstrip()
        if text.startswith("/*") or text.startswith("//"):
            _, sep, text = text.partition("*/" if text.startswith("/*") else "\n")
            if not sep:
                raise ValueError("Unterminated leading comment")
        else:
            break
    if not text:
        raise ValueError("Empty bundled translation unit")
    line = text.splitlines()[0]
    return bool(re.fullmatch(r'#\s*include\s*"hb\.hh"\s*(?://.*)?', line))


def population(repo):
    repo = Path(repo).resolve(strict=True)
    git = lambda *args: subprocess.check_output(["git", "--no-optional-locks", "-C", str(repo), *args], text=True)
    directory = "3rdparty/harfbuzz"
    tree = git("rev-parse", "HEAD:"+directory).strip()
    if tree != "efadfe895bb6173c28b8c00f3b96c18f2fc27abf" or git("status", "--porcelain", "--untracked-files=all", "--", directory):
        raise ValueError("Expected the clean bundled HarfBuzz subtree from OpenCV 8b5e515")
    paths = sorted(n for n in git("ls-tree", "-r", "--name-only", "-z", "HEAD", "--", directory+"/src").split("\0")
                   if n.endswith(".cc"))
    included, excluded = [], []
    for name in paths:
        data = (repo/name).read_bytes()
        dest = included if first_include(data.decode("utf-8-sig")) else excluded
        dest.append({"source": name, "sha256": hashlib.sha256(data).hexdigest()})
    if not any(v["source"] == directory+"/src/hb-common.cc" for v in included):
        raise ValueError("The anchor source does not have the selected first include")
    return {"pin": git("rev-parse", "HEAD").strip(), "vendor_tree": tree, "included": included, "excluded": excluded}


def configured_population(repo, build):
    from run import argv
    repo, build = (Path(v).resolve(strict=True) for v in (repo, build))
    result = population(repo)
    cache = dict(re.findall(r"^([A-Za-z0-9_]+):[^=\n]+=(.*)$", (build/"CMakeCache.txt").read_text(
        encoding="utf-8-sig"),flags=re.M))
    if cache["CMAKE_GENERATOR"] != "Ninja" or Path(cache["CMAKE_HOME_DIRECTORY"]).resolve() != repo:
        raise ValueError("Expected this source tree's Ninja build")
    db = json.loads((build/"compile_commands.json").read_text(encoding="utf-8-sig"))
    signatures = {}
    def norm(v):
        v = v.replace("\\","/")
        for root, tag in ((repo,"<source>"),(build,"<build>")):
            v = re.sub(re.escape(root.as_posix()),tag,v,flags=re.I)
        return v
    for e in db:
        cwd = Path(e["directory"])
        obj = (cwd/e["output"]).resolve().relative_to(build).as_posix()
        if "/CMakeFiles/libharfbuzz.dir/" not in "/"+obj:
            continue
        file = (cwd/e["file"]).resolve(strict=True)
        rel = file.relative_to(repo).as_posix()
        args = argv(e)
        inputs = [i for i,v in enumerate(args) if v.replace("\\","/").casefold() == file.as_posix().casefold()]
        if len(inputs)!=1 or rel in signatures or cwd.resolve()!=build:
            raise ValueError("Ambiguous vendor command: "+rel)
        if any(v[:3].lower() in ("/yu","-yu","/yc","-yc","/fi","-fi") or v=="-include-pch" for v in args):
            raise ValueError("Existing forced prefix or PCH in the vendor target")
        signatures[rel] = tuple(norm(v) for i,v in enumerate(args) if i!=inputs[0] and
                                not v.startswith(("/Fo","-Fo","/Fd","-Fd")))
    expected = {v["source"] for k in ("included","excluded") for v in result[k]}
    if set(signatures)!=expected or len(set(signatures.values()))!=1:
        raise ValueError("The configured static target is not the single pinned command family")
    anchor = "3rdparty/harfbuzz/src/hb-common.cc"
    signature = signatures[anchor]
    required = ('-DHB_TINY', '-DHB_HAS_RASTER', '-DHB_NO_VAR_COMPOSITES', '-DHB_CONFIG_OVERRIDE_H="hb-opencv-config.hh"')
    if not all(v in signature for v in required):
        raise ValueError("Unexpected bundled shaping feature definitions")
    result.update(target="libharfbuzz",anchor=anchor,signature=signature,target_source_count=len(signatures))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for n in ("source","build","output"):
        parser.add_argument("--"+n,type=Path,required=True)
    args = parser.parse_args()
    result = configured_population(args.source,args.build)
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2);f.write("\n")
    print(f"{len(result['included'])} prefix users; all {result['target_source_count']} library objects must be charged.")
