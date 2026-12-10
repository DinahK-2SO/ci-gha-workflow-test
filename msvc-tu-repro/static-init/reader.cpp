#include "rows.hpp"

static unsigned calls;
int observe(int value) noexcept
{
    return value + 13 * static_cast<int>(++calls);
}

int main()
{
    unsigned i = 0, expected_calls = 0;
    for (const auto& row : rows) {
        unsigned value = 3 * i + 1;
#if defined(PROBE_RUNTIME)
        if (i == 0 || i + 1 == PROBE_COUNT)
            value += 13 * ++expected_calls;
#endif
        if (row.first != value || row.second != ((17 * i + 7) & 65535))
            return 1;
        ++i;
    }
    return i == PROBE_COUNT && calls == expected_calls ? 0 : 2;
}
