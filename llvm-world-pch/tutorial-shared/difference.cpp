#include "helpers.hpp"
int difference(const cv::Mat1i& m) { return m(m.rows-1,m.cols-1)-m(0,0); }
