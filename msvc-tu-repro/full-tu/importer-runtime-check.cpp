#include <opencv2/dnn.hpp>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>

int main(int argc, char** argv)
{
    if (argc != 5)
        return 2;
    const std::string kind(argv[1]);
    if (kind != "onnx" && kind != "tflite")
        return 2;
    char* end = nullptr;
    const long count = std::strtol(argv[4], &end, 10);
    if (end == argv[4] || *end != '\0' || count < 1 || count > 10000)
        return 2;
    std::ifstream input(argv[2], std::ios::binary);
    if (!input)
        return 3;
    const std::vector<char> model{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    if (input.bad() || model.empty())
        return 3;
    std::ofstream output(argv[3], std::ios::binary | std::ios::trunc);
    if (!output)
        return 4;
    cv::setNumThreads(1);
    std::vector<cv::String> reference;
    std::int64_t elapsed = 0;
    for (long i = 0; i <= count; ++i)
    {
        const auto start = std::chrono::steady_clock::now();
        cv::dnn::Net net = kind == "onnx"
            ? cv::dnn::readNetFromONNX(model.data(), model.size(), cv::dnn::ENGINE_OPENCV)
            : cv::dnn::readNetFromTFLite(model.data(), model.size(), cv::dnn::ENGINE_OPENCV);
        const auto stop = std::chrono::steady_clock::now();
        if (net.empty())
            return 5;
        const auto names = net.getLayerNames();
        if (names.empty())
            return 5;
        if (i == 0)
        {
            reference = names;
            for (const auto& name : names)
                output << name.size() << ':' << name << '\n';
        }
        else
        {
            if (names != reference)
                return 6;
            elapsed += std::chrono::duration_cast<std::chrono::nanoseconds>(stop - start).count();
        }
    }
    output.close();
    if (output.fail())
        return 7;
    std::cout << elapsed << '\n';
    return 0;
}
