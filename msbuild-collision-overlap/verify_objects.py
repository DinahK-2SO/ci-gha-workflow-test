"""Bind tracked /Fo and /D settings to actual native objects for this pinned subset."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys


def fingerprint(raw, arch):
    if raw[:4] == b"\0\0\xff\xff":
        if len(raw) < 56 or raw[12:28] != bytes.fromhex("c7a1bad1eebaa94baf20faf66aa4dcb8"):
            raise ValueError("not a native bigobj")
        machine, stamp = struct.unpack_from("<H", raw, 6)[0], 8
    else:
        if len(raw) < 20:
            raise ValueError("truncated COFF")
        machine, stamp = struct.unpack_from("<H", raw)[0], 4
    if machine != {"x64":0x8664,"arm64":0xaa64}[arch.lower()]:
        raise ValueError("wrong object machine type")
    return hashlib.sha256(raw[:stamp]+bytes(4)+raw[stamp+4:]).hexdigest()


def tracked(out):
    index = {}
    for file in sorted(out.glob("CL.command.*.tlog")):
        lines = file.read_text(encoding="utf-16").splitlines()
        if len(lines) % 2:
            raise ValueError(f"incomplete tracker: {file}")
        for key, command in zip(lines[::2], lines[1::2]):
            if not key.startswith("^") or "|" in key or not command or command.startswith("^"):
                raise ValueError(f"ambiguous tracker key: {key}")
            p = Path(key[1:]).resolve()
            if p in index:
                raise ValueError(f"duplicate tracker entry for {p}")
            index[p] = command
    return index


def capture(project, src, inputs, out, arch):
    keys = inputs.read_text(encoding="utf-8-sig").splitlines()
    index = tracked(out)
    paths = {k:(src/k).resolve() for k in keys}
    if set(paths.values()) != set(index):
        raise ValueError("compiler tracker did not contain exactly the expected full paths")
    intdir = project.parent / "opencv_world.dir" / "Release"
    result, outputs = {}, set()
    for key, path in paths.items():
        cmd = index[path]
        names = re.findall(r'(?:^|\s)[/-]Fo(?:"([^"]+)"|(\S+))', cmd, re.I)
        if len(names) != 1:
            raise ValueError(f"missing/ambiguous /Fo for {key}")
        name = next(v for v in names[0] if v)
        obj = project.parent / name
        if name.endswith(("\\","/")):
            obj = obj / (path.stem + ".obj")
        obj = obj.resolve()
        if not obj.is_relative_to(intdir) or obj in outputs:
            raise ValueError(f"duplicate or out-of-project object for {key}")
        outputs.add(obj)
        macros = set(re.findall(r'(?:^|\s)[/-]D\s*"?([\w]+(?:=[^"\s]+)?)', cmd))
        wanted = {
            "modules/core/src/parallel/parallel.cpp":{"DEBUG_POSTFIX=d","PARALLEL_ENABLE_PLUGINS=1"},
            "modules/core/src/alloc.cpp":{"HAVE_MALLOC_H=1","HAVE_WIN32_ALIGNED_MALLOC=1"},
            "modules/videoio/src/backend_plugin.cpp":{"DEBUG_POSTFIX=d"},
        }.get(key, set())
        scoped = {m for m in macros if m.split("=")[0] in {"DEBUG_POSTFIX","PARALLEL_ENABLE_PLUGINS","HAVE_MALLOC_H","HAVE_WIN32_ALIGNED_MALLOC"}}
        if scoped != wanted:
            raise ValueError(f"unexpected per-source macros for {key}: {sorted(scoped)}")
        raw = obj.read_bytes()
        result[key] = {"object":obj.relative_to(intdir).as_posix().lower(), "bytes":len(raw),
                       "scoped_defines":sorted(scoped), "command_sha256":hashlib.sha256(cmd.encode()).hexdigest(),
                       "coff_without_timestamp_sha256":fingerprint(raw,arch)}
    if outputs != set(intdir.rglob("*.obj")):
        raise ValueError("actual object set differs from tracked outputs")
    return result


if __name__ == "__main__":
    project, src, inputs, out = (Path(s).resolve() for s in sys.argv[1:5])
    result = capture(project,src,inputs,out,sys.argv[5])
    with (out/"outputs.json").open("x", encoding="utf-8") as file:
        json.dump(result,file,indent=2,sort_keys=True)
        file.write("\n")
