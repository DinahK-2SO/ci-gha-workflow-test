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

cv::Mat readFloats(const char* path, int columns)
{
    cv::Mat values(1, columns, CV_32F);
    std::ifstream input(path, std::ios::binary);
    const auto size = static_cast<std::streamsize>(columns * sizeof(float));
    input.read(reinterpret_cast<char*>(values.ptr<float>()), size);
    require(input.gcount() == size && input.peek() == std::char_traits<char>::eof(), "wrong reference tensor size");
    return values;
}
}

int main(int argc, char** argv)
{
    if (argc != 4 && argc != 7) return 2;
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
        if (argc == 7)
        {
            const cv::MatShape dims({2, 2, 3});
            float samples[12] = {3.e-6f, 0, 0, 0, 0, 0, 4.e-6f, 0, 0, 0, 0, 0};
            cv::Mat input(dims, CV_32F, samples);
            cv::Mat expected(dims, CV_32F, cv::Scalar(0));
            expected.ptr<float>()[0] = 0.6f;
            expected.ptr<float>()[6] = 0.8f;
            auto onnx = cv::dnn::readNetFromONNX(cv::String(argv[4]), cv::dnn::ENGINE_OPENCV);
            onnx.setInput(input);
            const auto normResult = onnx.forward();
            require(normResult.shape() == expected.shape() && cv::checkRange(normResult) &&
                    cv::norm(normResult, expected, cv::NORM_INF) < 1.e-6, "ONNX L2 inference mismatch");
            auto lite = cv::dnn::readNetFromTFLite(cv::String(argv[2]), cv::dnn::ENGINE_OPENCV);
            lite.setInput(readFloats(argv[5], 2));
            const auto fcResult = lite.forward();
            const auto fcExpected = readFloats(argv[6], 3);
            require(fcResult.shape() == fcExpected.shape() && cv::checkRange(fcResult) &&
                    cv::norm(fcResult, fcExpected, cv::NORM_INF) < 1.e-5, "TFLite FC inference mismatch");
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
