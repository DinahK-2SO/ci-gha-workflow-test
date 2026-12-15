# Bundled JPEG precision check

Copy this folder by itself. Supply a C11 compiler, CMake 3.20+, a compatible native generator, and the matching static libjpeg-turbo archive, public source headers and generated configuration from a completed build. The reference source is [OpenCV's bundled JPEG library](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca/3rdparty/libjpeg-turbo). Its memory I/O, lossless compressor/decompressor and 8-, 12- and 16-bit scanline interfaces must be enabled. An arbitrary system JPEG package may not provide these APIs. No media, downloads, HOBL, notes checkout or architecture override is required.

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DJPEG_SOURCE_INCLUDE_DIR=$publicHeaders" "-DJPEG_CONFIG_INCLUDE_DIR=$configHeaders" "-DJPEG_ARCHIVE=$archive"
cmake --build build
foreach ($bits in 8,12,16) {
  .\build\jpeg_precision_check.exe $bits ".\result-$bits.jpg"
  if ($LASTEXITCODE) { throw "JPEG check failed: $bits" }
}
```

Use new output filenames. Each path encodes a generated grayscale image with its actual precision-specific API, checks the encoded precision, decodes every sample losslessly including its maximum value, and saves the complete compressed image. Compare the three original files and numerical receipts with corresponding outputs from any candidate; do not compare one precision with another. For an MSVC-ABI build, verify the expanded link uses the intended archive and inspect `build\precision.map` for the six typed scanline functions. This is a functional check, not an OpenCV wall-clock or lossy JPEG test.
