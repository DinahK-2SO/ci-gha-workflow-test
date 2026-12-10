#include "unicode-data.hpp"
#include <cstdint>

namespace {
void mix(std::uint32_t& digest, std::uint32_t word)
{
    digest = (digest ^ word) * 16777619u;
}

template<class T> void add(std::uint32_t& digest, const T& table)
{
    mix(digest, static_cast<std::uint32_t>(table.size()));
    for (const auto& row : table) {
        mix(digest, row.first);
        mix(digest, row.second);
    }
}
}

extern "C" __declspec(dllexport) std::uint32_t unicode_load_digest()
{
    std::uint32_t digest = 2166136261u;
    add(digest, cv::dnn::unicode_ranges_flags);
    add(digest, cv::dnn::unicode_map_lowercase);
    add(digest, cv::dnn::unicode_map_uppercase);
    return digest;
}
