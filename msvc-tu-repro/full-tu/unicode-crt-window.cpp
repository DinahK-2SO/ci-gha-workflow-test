#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace {
LARGE_INTEGER begin{}, end{};
struct MarkLibraryInit {
    MarkLibraryInit() noexcept { QueryPerformanceCounter(&begin); }
};
// The driver verifies the library-stage marker precedes the producer's user-stage initializers in the link map.
#pragma init_seg(lib)
MarkLibraryInit marker;
}

extern "C" BOOL WINAPI DllMain(HINSTANCE, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
        QueryPerformanceCounter(&end);
    return TRUE;
}

extern "C" __declspec(dllexport) LONGLONG unicode_crt_ticks()
{
    return begin.QuadPart > 0 && end.QuadPart > begin.QuadPart ? end.QuadPart - begin.QuadPart : -1;
}
