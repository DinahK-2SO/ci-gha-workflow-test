#include "api.hpp"
#include <algorithm>

int with_bias(int value)
{
    return std::max(value,0)+5;
}
