# MSBuild project-reference order probe

Copy this entire folder. In native Windows PowerShell 7.2+, run, for example:

```powershell
.\Run.ps1 -VSRoot 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools' -CMake cmake -OutputDirectory C:\temp\reference-run-01
```

Requires native VS 2022 C++ tools, a Windows SDK, .NET Framework 4.x with its
C# compiler and CMake 3.20+ with the Visual Studio generator. For another VS
major supply its matching generator. Use `-Architecture ARM64` on native ARM64.
No OpenCV, HOBL, network or package download is required. The output path must
not exist. Each of the three configurations starts with no objects or DLL;
each builds the same DLL and runs an executable that checks its return value.

* **stock**: a single executable project both compiles the consumer and links the producer.
* **pass-option**: the same graph with only MSBuild's
  `AllowParallelCompileInReferencedProjects=true` added to the invocation.
* **split-object**: CMake gives the consumer compilation a separate OBJECT
  target. The executable still links the producer normally, and the compiler
  still depends on the real build-generated API header.

A two-second pre-link marker on the DLL in **all** arms makes overlap observable;
this fixture measures **event order**, never production wall-time gains. The
runner uses the generated ALL_BUILD project and the same four-slot settings
per arm. In `summary.json` negative compile offsets mean compilation began or
ended before the DLL link task finished. Consumer linking must still follow
the producer link, and the executed consumer must return its expected value.
A pass-option build need not exhibit overlap; that is an experimental outcome.

The per-arm `events.tsv` contains UTC ticks and project/target/task contexts;
`native.binlog` supports local replay with the corresponding MSBuild toolset.
Keep raw build logs and machine paths in approved storage. An MSBuild project
start, reference-target span, or compiler task start is **not** an OS worker
admission timestamp. The probe does not modify any existing project or SDK.

## Optional real-source discriminator

For a separate **fresh, disposable, already configured** native Visual Studio
OpenCV 5.x tree at `8b5e51541d6ae89aa8a122558d86cec67301eeca`, enable shared
world and examples and supply that build directory. This optional step needs the
external OpenCV sources, configure-time tools and any selected dependency cache.
It does not fetch or configure them. For example:

```powershell
 .\Test-GeneratedSamples.ps1 -BuildDirectory C:\work\fresh-cv -MSBuild 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\amd64\MSBuild.exe' -OutputDirectory C:\work\sample-evidence
```

The check confirms both generated projects reference world, runs **only** their
`ClCompile` targets, then requires two new objects and no world DLL/import
library. It creates intermediate outputs in the disposable tree and keeps the
logs and hashes in the fresh evidence directory. `BuildProjectReferences=false`
is for this compile-only discriminator, **not** a proposed build configuration.
