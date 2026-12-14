# Generated ONNX object and public importer check

Copy this folder by itself. Use C++17, CMake 3.20+, a compatible toolchain, shared OpenCV 5 world with DNN and a built bundled protobuf archive, matching headers, and the original or measured generated ONNX object. There is no network, Python model package, external model, accelerator, HOBL, notes checkout or architecture choice in the case.

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DOpenCV_DIR=$OpenCV_DIR" "-DONNX_SCHEMA_INCLUDE=$schemaHeaders" "-DPROTOBUF_SOURCE_INCLUDE=$protobufHeaders" "-DPROTOBUF_ARCHIVE=$protobuf" "-DGENERATED_ONNX_OBJECT=$object" "-DEXISTING_PCH_OBJECT=$creator"
cmake --build build
.\build\schema_message_check.exe .\new-schema
.\build\public_onnx_check.exe .\new-schema\model.onnx .\new-public
```

The direct executable links the supplied object and protobuf library. It creates a valid typed ONNX Add graph, checks dimensions, fields and initializer data after parsing, and saves the round-tripped bytes. When the original world already contains a PCH creator, keep the same creator object in both direct links. Verify linker inputs before attributing results. The separate public executable links OpenCV, not the supplied object or static protobuf archive. It imports the file and memory buffer, runs both on CPU and checks every output bit. Windows stages the selected DLL beside that executable. An established model/reference can be checked with only the public target using `-DBUILD_SCHEMA_CHECK=OFF`.
