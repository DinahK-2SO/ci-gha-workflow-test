#include <opencv2/core.hpp>
#include <opencv2/dnn.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>

#include <cmath>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

namespace {
void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
}

int main(int argc, char** argv) {
    try {
        if (argc != 3) throw std::invalid_argument("usage: world-product-check model.onnx expected-world.dll");
        const auto module = GetModuleHandleW(L"opencv_world520.dll");
        wchar_t loaded[32768];
        const DWORD length = module ? GetModuleFileNameW(module, loaded, 32768) : 0;
        require(length && length < 32768 && std::filesystem::equivalent(loaded, argv[2]), "wrong loaded world DLL");
        cv::setNumThreads(1);
        cv::Mat src(29, 37, CV_8UC3);
        for (int y = 0; y < src.rows; ++y)
            for (int x = 0; x < src.cols; ++x)
                src.at<cv::Vec3b>(y,x) = cv::Vec3b((3*x+y)%256, (x+5*y)%256, (7*x+11*y)%256);
        cv::Mat flipped;
        cv::flip(src, flipped, 1);
        std::vector<unsigned char> png;
        require(cv::imencode(".png", flipped, png), "PNG encode failed");
        const auto image = cv::imdecode(png, cv::IMREAD_UNCHANGED);
        require(image.type() == src.type() && image.size() == src.size(), "wrong decoded type/shape");
        for (int y = 0; y < src.rows; ++y)
            for (int x = 0; x < src.cols; ++x)
                require(image.at<cv::Vec3b>(y,x) == src.at<cv::Vec3b>(y,src.cols-1-x), "unexpected PNG pixel");
        float values[12];
        for (int i = 0; i < 6; ++i) {
            values[i] = 3.f * (i+1);
            values[i+6] = 4.f * (i+1);
        }
        const cv::MatShape dims({2,2,3});
        cv::Mat input(dims, CV_32F, values);
        auto net = cv::dnn::readNetFromONNX(cv::String(argv[1]), cv::dnn::ENGINE_OPENCV);
        net.setInput(input);
        const auto result = net.forward();
        require(result.shape() == input.shape() && result.type() == CV_32F && result.isContinuous(), "wrong tensor type/shape");
        for (int i = 0; i < 12; ++i) {
            const float v = result.ptr<float>()[i];
            require(std::isfinite(v) && std::abs(v - (i < 6 ? 0.6f : 0.8f)) < 1.e-6f, "unexpected normalized tensor element");
        }
        std::cout << "PASS: mirrored PNG pixels and axis-0 L2 tensor match scalar expectations\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
