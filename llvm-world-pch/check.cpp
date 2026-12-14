#if defined(FIXTURE_WORLD_STL_PCH) || defined(HB_HH)
#error A private library PCH must not reach a separate client.
#endif
#include <cstdio>

#define WORLD_WORKER(id) int worker_##id(int);
#include "worker_ids.inc"
#undef WORLD_WORKER
extern "C" int c_control(void);
int bypass_control();

int main()
{
    int (*const workers[])(int) = {
#define WORLD_WORKER(id) worker_##id,
#include "worker_ids.inc"
#undef WORLD_WORKER
    };
    const int count = static_cast<int>(sizeof(workers) / sizeof(workers[0]));
    const int sample = count < 16 ? 16 : count + 1;
    for (int i = 0; i < count; ++i) {
        const int radius = i + 1;
#ifdef CHECK_HB_WORKERS
        if (workers[i](-sample) != -radius || workers[i](0) != 0 || workers[i](sample) != radius) {
#else
        const int digits = radius < 10 ? 1 : radius < 100 ? 2 : 3;
        if (workers[i](-sample) != digits - radius || workers[i](0) != digits || workers[i](sample) != digits + radius) {
#endif
            std::fprintf(stderr, "Worker %d failed its three reference values\n", radius);
            return 1;
        }
    }
    if (c_control() != 11 || bypass_control() != 13) {
        std::fputs("An unaffected control returned the wrong value\n", stderr);
        return 2;
    }
    std::printf("%d workers, C and opted-out C++ controls OK\n", count);
}
