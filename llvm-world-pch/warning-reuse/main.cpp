#include "api.hpp"
#include <cstdio>

int main()
{
    if (message_value(2)!=22 || message_value(-4)!=34) {
        std::fputs("Message values or virtual dispatch differ.\n",stderr);
        return 1;
    }
    std::puts("message(2)=22; message(-4)=34");
}
