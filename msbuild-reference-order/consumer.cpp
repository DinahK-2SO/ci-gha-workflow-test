#include "api.hpp"
#include <cstdio>

int main() {
    const int value = reference_value(probe_input);
    std::printf("%d\n", value);
    return value == 52 ? 0 : 1;
}
