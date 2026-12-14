#ifdef FIXTURE_WORLD_STL_PCH
#error A private library PCH must not reach a separate client.
#endif
#include <cstdio>

int worker_1(int), worker_2(int), worker_3(int), worker_4(int);
int worker_5(int), worker_6(int), worker_7(int), worker_8(int);
extern "C" int c_control(void);
int bypass_control();

int main()
{
    int (*const workers[])(int) = {worker_1, worker_2, worker_3, worker_4,
                                   worker_5, worker_6, worker_7, worker_8};
    for (int i = 0; i < 8; ++i) {
        const int radius = i + 1;
        if (workers[i](-16) != 1 - radius || workers[i](0) != 1 || workers[i](16) != 1 + radius) {
            std::fprintf(stderr, "Worker %d failed its three reference values\n", radius);
            return 1;
        }
    }
    if (c_control() != 11 || bypass_control() != 13) {
        std::fputs("An unaffected control returned the wrong value\n", stderr);
        return 2;
    }
    std::puts("Eight workers, C and opted-out C++ controls OK");
}
