#include "helpers.hpp"
int positive(const cv::Mat1i& m)
{
    cv::Mat mask;
    cv::compare(m,0,mask,cv::CMP_GT);
    return cv::countNonZero(mask);
}
