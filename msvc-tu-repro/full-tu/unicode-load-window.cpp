#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <array>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <iterator>

namespace {
bool parse(const char* arg, std::uint32_t& value)
{
    const char* end = arg + std::strlen(arg);
    auto parsed = std::from_chars(arg, end, value);
    return parsed.ec == std::errc{} && parsed.ptr == end;
}

bool load(const std::filesystem::path& path, std::uint32_t expected, LONGLONG* ticks, LONGLONG* crt)
{
    if (GetModuleHandleW(L"unicode-quality.dll"))
        return false;
    LARGE_INTEGER start{}, end{};
    if (ticks && !QueryPerformanceCounter(&start))
        return false;
    HMODULE h = LoadLibraryExW(path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!h)
        return false;
    bool ok = !ticks || QueryPerformanceCounter(&end) != FALSE;
    wchar_t loaded[32768];
    auto n = GetModuleFileNameW(h, loaded, static_cast<DWORD>(std::size(loaded)));
    std::error_code ec;
    auto digest = reinterpret_cast<std::uint32_t (*)()>(GetProcAddress(h, "unicode_load_digest"));
    ok = ok && n && n < std::size(loaded) && std::filesystem::equivalent(path, loaded, ec) && !ec && digest && digest() == expected;
    if (crt) {
        auto interval = reinterpret_cast<LONGLONG (*)()>(GetProcAddress(h, "unicode_crt_ticks"));
        *crt = interval ? interval() : -1;
        ok = ok && *crt > 0 && *crt <= end.QuadPart - start.QuadPart;
    }
    if (!FreeLibrary(h) || GetModuleHandleW(L"unicode-quality.dll"))
        return false;
    if (ticks) {
        *ticks = end.QuadPart - start.QuadPart;
        ok = ok && *ticks > 0;
    }
    return ok;
}
}

int main(int argc, char** argv)
{
    std::uint32_t blocks{}, expected{};
    const bool with_crt = argc == 4 && std::strcmp(argv[3], "--crt-window") == 0;
    if ((argc != 3 && !with_crt) || !parse(argv[2], expected))
        return 2;
    const bool smoke = std::strcmp(argv[1], "--smoke") == 0;
    if (smoke && with_crt)
        return 2;
    if (!smoke && (!parse(argv[1], blocks) || blocks < 4 || blocks > 1000))
        return 2;
    wchar_t own[32768];
    auto n = GetModuleFileNameW(nullptr, own, static_cast<DWORD>(std::size(own)));
    LARGE_INTEGER frequency{};
    if (!n || n >= std::size(own) || (!smoke && !QueryPerformanceFrequency(&frequency)))
        return 3;
    const auto root = std::filesystem::path(own).parent_path();
    const std::array<std::filesystem::path, 3> paths = {
        root / L"stock" / L"unicode-quality.dll", root / L"candidate" / L"unicode-quality.dll", root / L"repeat" / L"unicode-quality.dll"
    };
    LONGLONG ticks{}, crt{};
    for (int warm = 0; warm < (smoke ? 1 : 8); ++warm)
        for (const auto& path : paths)
            if (!load(path, expected, nullptr, nullptr))
                return 4;
    if (smoke)
        return 0;
    std::puts(with_crt ? "block,contrast,position,variant,ticks,frequency,crt_ticks" : "block,contrast,position,variant,ticks,frequency");
    for (std::uint32_t block = 0; block < blocks; ++block) {
        const char* order = block % 2 == 0 ? "ABBAACCA" : "CAACBAAB";
        for (int i = 0; i < 8; ++i) {
            char arm = order[i];
            if (!load(paths[arm - 'A'], expected, &ticks, with_crt ? &crt : nullptr))
                return 5;
            bool treatment = block % 2 == 0 ? i < 4 : i >= 4;
            std::printf("%u,%s,%d,%c,%lld,%lld", block + 1, treatment ? "AB" : "AA", i % 4 + 1, arm, ticks, frequency.QuadPart);
            if (with_crt)
                std::printf(",%lld", crt);
            std::putchar('\n');
        }
    }
}
