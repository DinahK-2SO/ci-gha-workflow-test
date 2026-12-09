#include <opencv2/core.hpp>
#include <opencv2/dnn.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <opencv2/videoio/registry.hpp>
#include <chrono>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
void require(bool ok, const char* message)
{
    if (!ok) throw std::runtime_error(message);
}

void imageWork(const cv::Mat& src, cv::Mat& blurred, cv::Mat& resized)
{
    cv::GaussianBlur(src, blurred, cv::Size(5, 5), 1.1, 0, cv::BORDER_REFLECT);
    cv::resize(blurred, resized, cv::Size(173, 131), 0, 0, cv::INTER_LINEAR);
}
}

int main(int argc, char** argv)
{
    if (argc != 4) return 2;
    try
    {
        cv::setNumThreads(1);
        std::ofstream out(argv[3], std::ios::binary | std::ios::trunc);
        require(out.is_open(), "output not opened");
        cv::Mat source(223, 271, CV_8UC3);
        cv::RNG rng(21901);
        rng.fill(source, cv::RNG::UNIFORM, 0, 256);
        cv::Mat blur, resize;
        imageWork(source, blur, resize);
        const auto start = std::chrono::steady_clock::now();
        for (int i = 0; i < 80; ++i)
            imageWork(source, blur, resize);
        const auto end = std::chrono::steady_clock::now();
        require(resize.isContinuous() && resize.type() == CV_8UC3, "unexpected image");
        out.write(reinterpret_cast<const char*>(resize.ptr()), static_cast<std::streamsize>(resize.total() * resize.elemSize()));
        cv::Mat fp(1, 2, CV_32FC1);
        fp.at<float>(0, 0) = 0.25f;
        fp.at<float>(0, 1) = 4.f;
        std::vector<unsigned char> encoded;
        require(cv::imencode(".exr", fp, encoded), "EXR encode failed");
        const auto decoded = cv::imdecode(encoded, cv::IMREAD_UNCHANGED);
        require(decoded.type() == fp.type() && decoded.size() == fp.size() && cv::norm(decoded, fp, cv::NORM_INF) == 0, "EXR mismatch");
        require(cv::videoio_registry::hasBackend(cv::CAP_OBSENSOR), "Orbbec registry mismatch");
        for (const auto& pair : {std::make_pair(std::string("onnx"),cv::String(argv[1])), std::make_pair(std::string("tflite"),cv::String(argv[2]))})
        {
            const auto net = pair.first == "onnx"
                ? cv::dnn::readNetFromONNX(pair.second, cv::dnn::ENGINE_OPENCV)
                : cv::dnn::readNetFromTFLite(pair.second, cv::dnn::ENGINE_OPENCV);
            require(!net.empty(), "model not loaded");
            const auto names = net.getLayerNames();
            require(!names.empty(), "model has no layers");
            out << '\n' << pair.first << '\n';
            for (const auto& name : names) out << name.size() << ':' << name << '\n';
        }
        out.close();
        require(!out.fail(), "output write failed");
        std::cout << std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count() << '\n';
        return 0;
    }
    catch (const std::exception& e)
    {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
