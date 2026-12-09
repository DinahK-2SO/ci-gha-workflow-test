#include "unicode-data.hpp"
#include <cstdint>
#include <fstream>
#include <ostream>

namespace {
void field(std::ostream& out, std::uint32_t value, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; ++i)
        out.put(static_cast<char>((value >> (8 * i)) & 0xff));
}
}

int main(int argc, char** argv)
{
    if (argc != 2)
        return 2;
    std::ofstream out(argv[1], std::ios::binary | std::ios::trunc);
    if (!out)
        return 3;
    const auto& ranges = cv::dnn::unicode_ranges_flags;
    if (ranges.size() < 2 || ranges.begin()->first != 0 ||
        (ranges.end() - 1)->first != cv::dnn::MAX_CODEPOINTS)
        return 4;
    for (const auto& range : ranges)
    {
        field(out, range.first, 4);
        field(out, range.second, 2);
    }
    for (auto it = ranges.begin(); it + 1 != ranges.end(); ++it)
    {
        if (it->first >= (it + 1)->first)
            return 5;
        for (auto cp = it->first; cp < (it + 1)->first; ++cp)
            field(out, it->second, 2);
    }
    out.close();
    return out.fail() ? 6 : 0;
}
