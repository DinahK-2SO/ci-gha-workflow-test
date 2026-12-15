#include "helpers.hpp"
int magnitude(const cv::Mat1i& m) { return static_cast<int>(cv::norm(m,cv::NORM_L1)); }
