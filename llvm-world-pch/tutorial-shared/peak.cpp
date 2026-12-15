#include "helpers.hpp"
int peak(const cv::Mat1i& m)
{
    double hi=0;
    cv::minMaxLoc(m,nullptr,&hi);
    return static_cast<int>(hi);
}
