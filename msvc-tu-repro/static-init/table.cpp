#include "rows.hpp"

constexpr int identity(int value) noexcept { return value; }
constexpr int first_value = 1;
#if defined(PROBE_CALL)
#define FIRST(x) identity(x)
#elif defined(PROBE_NAMED)
#define FIRST(x) static_cast<int>(first_value)
#elif defined(PROBE_RUNTIME)
#define FIRST(x) observe(x)
#else
#define FIRST(x) x
#endif
#if defined(PROBE_RUNTIME)
#define LAST(x) observe(x)
#else
#define LAST(x) x
#endif
#if defined(PROBE_EXPLICIT)
#define ROW(x, y) Row{x, y},
#else
#define ROW(x, y) {x, y},
#endif

#if defined(PROBE_CONSTINIT)
constinit
#endif
#if defined(PROBE_ARRAY)
const Row rows[PROBE_COUNT] = {
#elif defined(PROBE_STD_ARRAY)
const std::array<Row, PROBE_COUNT> rows = {{
#elif defined(PROBE_BACKING)
static constexpr std::initializer_list<Row> storage = {
#elif defined(PROBE_SPLIT_CONST)
static const std::initializer_list<Row> storage = {
#else
const std::initializer_list<Row> rows = {
#endif
#include "values.inc"
#if defined(PROBE_STD_ARRAY)
}};
#else
};
#endif
#if defined(PROBE_BACKING) || defined(PROBE_SPLIT_CONST)
const std::initializer_list<Row> rows = storage;
#endif
