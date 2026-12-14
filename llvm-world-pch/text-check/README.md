# Public bundled text-rendering check

Copy this entire folder. In a developer shell with a compatible C++17 compiler, CMake 3.20+ and Ninja, select a shared OpenCV 5 world build with the `FontFace` HarfBuzz renderer and its embedded variable sans font. No external font file, network, display, HOBL, notes repository or architecture switch is needed.

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DOpenCV_DIR=$OpenCV_DIR"
cmake --build build
.\build\shaping_check.exe .\new-baseline-results
```

This uses the public **FontFace** overloads, not the legacy stroke-font overload. It draws fixed Latin and combining-character strings, checks nonempty unclipped output, reads back the weight axis, and requires a changed weight to change the pixels and its restoration to reproduce the original. Four complete grayscale rasters and integer metrics are saved in the new output directory. To compare a candidate DLL, stage the same executable beside that verified library and compare the complete files byte-for-byte. This checks these valid embedded-font paths, not all scripts/fonts or shaping throughput.
