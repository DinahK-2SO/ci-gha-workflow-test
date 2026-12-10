#pragma once
#include <array>
#include <cstdint>
#include <initializer_list>
#include <utility>

#if defined(PROBE_AGGREGATE)
struct Row { std::uint32_t first; std::uint16_t second; };
#else
using Row = std::pair<std::uint32_t, std::uint16_t>;
#endif

#if defined(PROBE_ARRAY)
extern const Row rows[PROBE_COUNT];
#elif defined(PROBE_STD_ARRAY)
extern const std::array<Row, PROBE_COUNT> rows;
#else
extern const std::initializer_list<Row> rows;
#endif
int observe(int value) noexcept;
