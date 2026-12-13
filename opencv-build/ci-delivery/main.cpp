#include <iostream>
#ifdef PROBE_REJECT_BUILD
#error CI_ROUTE_INTENTIONAL_FAILURE
#endif
int probe_value();
int main() {
    const int value = probe_value();
    std::cout << value << '\n';
    return value == 73 ? 0 : 1;
}
