#include "unicode-data.hpp"
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <ostream>

namespace {
void field(std::ostream& out, std::uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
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
    using namespace cv::dnn;
    for (const auto* table : {&unicode_map_lowercase, &unicode_map_uppercase, &unicode_ranges_spacing_mark})
    {
        field(out, static_cast<std::uint32_t>(table->size()));
        for (const auto& entry : *table)
        {
            field(out, entry.first);
            field(out, entry.second);
        }
    }
    for (std::uint32_t cp = 0; cp < MAX_CODEPOINTS; ++cp)
    {
        const auto mapping = std::lower_bound(unicode_map_lowercase.begin(), unicode_map_lowercase.end(), cp,
            [](const auto& entry, std::uint32_t key) { return entry.first < key; });
        field(out, mapping != unicode_map_lowercase.end() && mapping->first == cp ? mapping->second : cp);
        const auto end = std::upper_bound(unicode_ranges_spacing_mark.begin(), unicode_ranges_spacing_mark.end(), cp,
            [](std::uint32_t key, const auto& range) { return key < range.first; });
        out.put(static_cast<char>(end != unicode_ranges_spacing_mark.begin() && cp <= (end - 1)->second));
    }
    out.close();
    return out.fail() ? 4 : 0;
}
