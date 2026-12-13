#include <opencv2/core.hpp>

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#endif

namespace {
constexpr int rows = 300, cols = 500, copies = 4;
constexpr unsigned seed = 809564;
struct Inputs { cv::Mat query, train; };

Inputs generate(int depth) {
    cv::RNG rng(seed);
    cv::Mat integers(rows, cols, CV_32S);
    rng.fill(integers, cv::RNG::UNIFORM, 0, 3);
    Inputs in;
    integers.convertTo(in.query, depth);
    in.train.create(rows * copies, cols, depth);
    const float step = depth == CV_8U ? 64.f : 0.25f;
    for (int j = 0; j < in.train.rows; ++j) {
        cv::Mat dst = in.train.row(j);
        in.query.row(j / copies).copyTo(dst);
        const int col = rng(cols);
        const float delta = rng.uniform(step * (j % copies), step * (j % copies + 1));
        cv::Mat cell = dst.col(col);
        cv::add(cell, cv::Scalar(delta), cell);
    }
    return in;
}

std::uint64_t fingerprint(const cv::Mat& m) {
    std::uint64_t h = 14695981039346656037ULL;
    for (int i = 0; i < m.rows; ++i)
        for (size_t j = 0; j < static_cast<size_t>(m.cols) * m.elemSize(); ++j)
            h = (h ^ m.ptr(i)[j]) * 1099511628211ULL;
    return h;
}

struct Oracle {
    std::vector<int> forward, reverse;
    std::vector<double> distance, reverseDistance;
};

// Exhaust every pair in ascending index order; strict improvement keeps the first tie.
template<class T, class Metric>
Oracle reference(const Inputs& in, Metric metric, bool l2) {
    const double inf = std::numeric_limits<double>::infinity();
    Oracle o;
    o.forward.assign(in.query.rows, -1); o.distance.assign(in.query.rows, inf);
    o.reverse.assign(in.train.rows, -1); o.reverseDistance.assign(in.train.rows, inf);
    for (int i = 0; i < in.query.rows; ++i) {
        const T* q = in.query.ptr<T>(i);
        for (int j = 0; j < in.train.rows; ++j) {
            const T* t = in.train.ptr<T>(j);
            double sum = 0;
            for (int k = 0; k < in.query.cols; ++k)
                sum += metric(q[k], t[k]);
            if (sum < o.distance[i]) { o.distance[i] = sum; o.forward[i] = j; }
            if (sum < o.reverseDistance[j]) { o.reverseDistance[j] = sum; o.reverse[j] = i; }
        }
    }
    for (int j = 0; j < in.train.rows; ++j)
        if (o.reverse[j] != j / copies)
            throw std::runtime_error("generated training row not closest to its source: " + std::to_string(j));
    for (int i = 0; i < in.query.rows; ++i)
        if (o.reverse[o.forward[i]] != i)
            throw std::runtime_error("generated query has no mutual nearest neighbor: " + std::to_string(i));
    if (l2) {
        for (double& d : o.distance) d = std::sqrt(d);
        for (double& d : o.reverseDistance) d = std::sqrt(d);
    }
    return o;
}

bool check(const char* label, const cv::Mat& q, const cv::Mat& t, int norm, bool cross,
           const std::vector<int>& indices, const std::vector<double>& distances) {
    cv::Mat dist, idx;
    const bool floating = norm == cv::NORM_L2;
    cv::batchDistance(q, t, dist, floating ? CV_32F : CV_32S, idx, norm, 1, cv::noArray(), 0, cross);
    if (idx.rows != q.rows || idx.cols != 1 || idx.type() != CV_32S ||
        dist.size() != idx.size() || dist.type() != (floating ? CV_32F : CV_32S))
        throw std::runtime_error("unexpected output shape/type");
    for (int i = 0; i < q.rows; ++i) {
        const double actual = floating ? static_cast<double>(dist.at<float>(i)) : dist.at<int>(i);
        // Each nearest L2 pair differs in at most one coordinate, so its norm is
        // exactly representable here. Do not mask an unmatched row by loosening tolerance.
        if (actual != distances[i] || idx.at<int>(i) != indices[i]) {
            std::cerr << label << " row=" << i << " expected(index,distance)=" << indices[i] << ','
                      << distances[i] << " actual=" << idx.at<int>(i) << ',' << actual << '\n';
            return false;
        }
    }
    return true;
}

void run(int depth, int threads, int rounds) {
    cv::setNumThreads(1);
    const Inputs in = generate(depth);
    const auto qhash = fingerprint(in.query), thash = fingerprint(in.train);
    const bool l2 = depth == CV_32F;
    const char* name = l2 ? "L2" : "Hamming";
    cv::setNumThreads(threads);
    const Inputs again = generate(depth);
    if (std::memcmp(in.query.data, again.query.data, in.query.total() * in.query.elemSize()) ||
        std::memcmp(in.train.data, again.train.data, in.train.total() * in.train.elemSize()))
        throw std::runtime_error("input generation changed with thread setting");
    unsigned char bits[256]{};
    for (int i = 1; i < 256; ++i) bits[i] = bits[i / 2] + (i % 2);
    Oracle o = l2 ? reference<float>(in, [](double a, double b) { return (a-b)*(a-b); }, true)
                  : reference<uchar>(in, [&bits](uchar a, uchar b) { return bits[a ^ b]; }, false);
    std::cout << name << " query/train FNV1a64=" << std::hex << qhash << '/' << thash << std::dec
              << " expected max distance=" << *std::max_element(o.distance.begin(), o.distance.end())
              << " min index=" << *std::min_element(o.forward.begin(), o.forward.end()) << '\n';
    const int norm = l2 ? cv::NORM_L2 : cv::NORM_HAMMING;
    for (int r = 0; r < rounds; ++r) {
        for (int arm = 0; arm < 2; ++arm) {
            const int n = (r + arm) % 2 ? threads : 1;
            cv::setNumThreads(n);
            if (cv::getNumThreads() != n) throw std::runtime_error("requested thread setting unavailable");
            std::cout << name << " round=" << r + 1 << " threads=" << n << std::endl;
            const bool cross = check("cross", in.query, in.train, norm, true, o.forward, o.distance);
            const bool forward = check("forward", in.query, in.train, norm, false, o.forward, o.distance);
            const bool reverse = check("reverse", in.train, in.query, norm, false, o.reverse, o.reverseDistance);
            if (!cross || !forward || !reverse) {
                std::cerr << "matched: cross=" << cross << " forward=" << forward << " reverse=" << reverse << '\n';
                throw std::runtime_error("descriptor output differs from scalar reference");
            }
        }
    }
    if (fingerprint(in.query) != qhash || fingerprint(in.train) != thash)
        throw std::runtime_error("input bytes changed during comparisons");
}

int positive(const char* value) {
    int n = 0;
    const char* end = value + std::strlen(value);
    const auto result = std::from_chars(value, end, n);
    if (result.ec != std::errc{} || result.ptr != end || n < 1)
        throw std::invalid_argument("threads and rounds must be positive integers");
    return n;
}
}

int main(int argc, char** argv) {
    try {
        if (argc != 3) throw std::invalid_argument("usage: descriptor-crosscheck THREADS ROUNDS");
        const int threads = positive(argv[1]), rounds = positive(argv[2]);
        if (threads < 2) throw std::invalid_argument("choose at least 2 threads for the second arm");
        std::cout << "OpenCV " << cv::getVersionString() << " pointer bits=" << sizeof(void*) * 8 << '\n';
        if (cv::getVersionString() != "4.10.0") throw std::runtime_error("expected a 4.10.0 runtime");
#ifdef _WIN32
        int found = 0;
        for (const wchar_t* name : {L"opencv_core4100.dll", L"opencv_world4100.dll"}) {
            if (HMODULE module = GetModuleHandleW(name)) {
                wchar_t path[32768];
                DWORD size = GetModuleFileNameW(module, path, 32768);
                if (!size || size >= 32768) throw std::runtime_error("cannot resolve loaded OpenCV DLL");
                std::wcout << L"loaded=" << path << L'\n';
                ++found;
            }
        }
        if (found != 1) throw std::runtime_error("expected exactly one 4.10.0 Release world/core DLL");
#endif
        std::cout << std::setprecision(17);
        run(CV_8U, threads, rounds);
        run(CV_32F, threads, rounds);
        std::cout << "PASS: every forward, reverse and mutual result matched.\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
}
