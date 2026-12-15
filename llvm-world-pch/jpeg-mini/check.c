#include <stdio.h>

#define JPEG_WORKER(bits, id) unsigned worker_##bits##_##id(unsigned);
#include "worker_ids.inc"
#undef JPEG_WORKER

int main(void)
{
    unsigned sums[2] = {0, 0};
#define JPEG_WORKER(bits, id) do { \
    unsigned x = (1u << ((bits) - 2)) + 1u; \
    unsigned value = worker_##bits##_##id(x); \
    if (value != ((x * ((id) + 1u) + 17u * (id)) % (1u << (bits)))) return 1; \
    sums[(bits) == 16] += value; \
} while (0);
#include "worker_ids.inc"
#undef JPEG_WORKER
    printf("12-bit sum %u; 16-bit sum %u\n", sums[0], sums[1]);
    return 0;
}
