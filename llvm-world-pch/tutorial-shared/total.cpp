#include "helpers.hpp"
int total(const cv::Mat1i& m) { return static_cast<int>(cv::sum(m)[0]); }
