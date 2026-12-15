#include "helpers.hpp"
#include <cstdio>

int main()
{
    int data[]={-1,2,3,4};
    cv::Mat1i m(2,2,data);
    if (total(m)!=8 || peak(m)!=4 || positive(m)!=3 || center(m)!=4 || magnitude(m)!=10 || difference(m)!=5)
        return 1;
    std::puts("registration inputs: 8 4 3 4 10 5");
}
