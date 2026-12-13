"""Use native compiler counter intervals, not MSBuild message order, to measure overlap."""
import argparse
import hashlib
import itertools
import json
import re
from collections import defaultdict
from pathlib import Path, PureWindowsPath

PHASE = re.compile(r"time\([^\r\n]*?[\\/](c1xx|c2)\.dll\)=\s*([\d.]+)s\s*<\s*(\d+)\s*-\s*(\d+)\s*>\s*[^\r\n[]*\[([^\]\r\n]+)\]", re.I)


def read_clocks(text, inputs, frequency):
    expected = {PureWindowsPath(p) for p in inputs}
    if not expected or len(expected) != len(inputs):
        raise ValueError("empty or duplicate expected source paths")
    clocks = defaultdict(dict)
    for phase, duration, left, right, path in PHASE.findall(text):
        p = PureWindowsPath(path)
        matches = [k for k in expected if k == p or (not k.is_absolute() and PureWindowsPath(*p.parts[-len(k.parts):]) == k)]
        if len(matches) != 1:
            raise ValueError(f"unmatched/ambiguous compiler path: {p}")
        key = matches[0].as_posix()
        a, b = int(left), int(right)
        if b <= a or frequency <= 0 or abs((b-a)/frequency - float(duration)) > 0.0001:
            raise ValueError(f"inconsistent clock: {key}")
        phase = phase.lower()
        if phase in clocks[key]:
            raise ValueError(f"duplicate {phase} record for {key}")
        clocks[key][phase] = [a,b]
    if set(clocks) != {k.as_posix() for k in expected} or any(set(pair) != {"c1xx","c2"} for pair in clocks.values()):
        raise ValueError("did not capture exactly one frontend and one backend for each selected source")
    for k, pair in clocks.items():
        if pair["c1xx"][1] > pair["c2"][0]:
            raise ValueError(f"unexpected overlapping phases within {k}")
    return dict(clocks)


def summarize(clocks, frequency):
    segments = [(s,a,b) for s,p in clocks.items() for a,b in p.values()]
    edges = sorted((t,delta) for _,a,b in segments for t,delta in ((a,1),(b,-1)))
    active = peak = 0
    union = concurrent = 0
    last = edges[0][0]
    for t, delta in edges:
        union += (t-last) * (active > 0)
        concurrent += (t-last) * (active > 1)
        active += delta
        peak = max(peak,active)
        last = t
    pairs = []
    for x,y in itertools.combinations(sorted(clocks),2):
        overlap = sum(max(0,min(b,d)-max(a,c)) for a,b in clocks[x].values() for c,d in clocks[y].values())
        if overlap:
            pairs.append({"sources":[x,y],"overlap_ms":overlap*1000/frequency,
                          "same_stem":PureWindowsPath(x).stem.casefold() == PureWindowsPath(y).stem.casefold()})
    return {"peak_simultaneous_source_phases":peak,"phase_union_ms":union*1000/frequency,
            "at_least_two_active_ms":concurrent*1000/frequency,"overlapping_pairs":pairs}


def decode_log(path):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8-sig", errors="replace")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("log",type=Path)
    p.add_argument("inputs",type=Path)
    p.add_argument("counter_frequency",type=int)
    p.add_argument("output",type=Path)
    p.add_argument("--only", help="expect just this source to compile during missing-object repair")
    args = p.parse_args()
    inputs = args.inputs.read_text(encoding="utf-8-sig").splitlines()
    if args.only and args.only not in inputs:
        p.error("--only must identify a selected full relative source path")
    clocks = read_clocks(decode_log(args.log),[args.only] if args.only else inputs,args.counter_frequency)
    result = summarize(clocks,args.counter_frequency)
    origin = min(x[0] for v in clocks.values() for x in v.values())
    result.update(counter_frequency=args.counter_frequency,log_sha256=hashlib.sha256(args.log.read_bytes()).hexdigest(),
                  source_phase_ticks={k:{p:[a-origin,b-origin] for p,(a,b) in v.items()} for k,v in sorted(clocks.items())})
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result,f,indent=2)
        f.write("\n")
