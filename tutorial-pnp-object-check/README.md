# Headless PnP tutorial helper object check

Copy this folder by itself. Use C++17, CMake 3.20+, Ninja, a compatible shared OpenCV 5 world build with the tutorial's modules, and its original PnP tutorial source headers, built helper objects and stock cube mesh. The source/data folder for the pinned baseline is [the original tutorial](https://github.com/opencv/opencv/tree/8b5e51541d6ae89aa8a122558d86cec67301eeca/samples/cpp/tutorial_code/calib3d/real_time_pose_estimation). Cache it before an offline run. Do not copy any of those external files into this test package or substitute a different mesh. No camera, GUI, network, HOBL, notes checkout or architecture override is used.

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DOpenCV_DIR=$OpenCV_DIR" "-DTUTORIAL_INCLUDE=$headers" "-DTUTORIAL_OBJECTS=$objectList"
cmake --build build
.\build\pnp_object_check.exe $boxPly .\new-output
```

`$objectList` contains six semicolon-separated absolute CMake object paths for Mesh, Model, ModelRegistration, PnPProblem, RobustMatcher and Utils. Do not add a main object. The otherwise independent checker uses all six original implementations: loads a real mesh, saves/reloads typed model data, checks registration/reset, projects a fixed point, checks rotation/translation and filters fixed match lists. Compare the entire output directory across the two original owners and the candidate. Verify the expanded linker inputs and, for MSVC-ABI builds, `helpers.map` before attributing results. This check is not interactive pose detection or a performance score.
