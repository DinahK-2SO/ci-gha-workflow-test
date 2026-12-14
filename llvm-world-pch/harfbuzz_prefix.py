"""Select the literal first-hb.hh sources from OpenCV's pinned bundled shaping library."""

import hashlib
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
