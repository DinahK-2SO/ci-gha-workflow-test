# Clang-cl world-style PCH comparison

Copy **only this folder**. Use Windows, a matching developer environment and SDK, a Windows MSVC-ABI clang-cl, CMake 3.20+, Ninja and Python 3.8+. No model, source checkout, package download, network access or HOBL is needed. The compiler and its environment select the architecture. Native timing requires both the compiler process image and the target executable to match the OS; `--check-only` allows a runnable emulated target and emits no timed trials.

```powershell
python .\run.py --output C:\results\new-world-pch-case
```

Choose a **new** local result directory outside this folder. Use `--compiler`, `--cmake` and `--ninja` for tool paths if needed. The two Release trees differ only by a target-private C++ PCH. The same STL prefix appears in the source of every worker; a C source, an explicitly opted-out C++ source and the separate client must not inherit it.

The runner requests all worker objects together at a fixed job budget (default four). The default is eight workers; for a scale comparison, set `--workers` to an independently established consumer count **before** timing. It removes only the named objects and generated PCH outputs in its own new trees. Each B trial pays for creation; A has no PCH. It checks Ninja's actual action log and equal non-PCH commands, then links and executes the same reference checks outside the clock. After warmups it rotates AB/AA/BA three times. Both ordered median benefits must exceed the maximum absolute unchanged AA difference. `result.json` and per-trial logs remain in the output directory. This is a paid synthetic batch, not a clean OpenCV build.
