#include "helpers.hpp"
#include <cstdio>

int main()
{
    int data[]={6,-2,0,-3};
    cv::Mat1i m(2,2,data);
    if (total(m)!=1 || peak(m)!=6 || positive(m)!=1 || center(m)!=-3 || magnitude(m)!=11 || difference(m)!=-9)
        return 1;
    std::puts("detection inputs: 1 6 1 -3 11 -9");
}
