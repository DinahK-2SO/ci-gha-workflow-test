#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <opencv2/dnn/dnn.hpp>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>

namespace {
std::uint32_t word(std::istream& input)
{
    unsigned char b[4];
    if (!input.read(reinterpret_cast<char*>(b), sizeof b))
        throw std::runtime_error("Truncated tokenizer fixture");
    return std::uint32_t(b[0]) | (std::uint32_t(b[1]) << 8) | (std::uint32_t(b[2]) << 16) | (std::uint32_t(b[3]) << 24);
}

std::string text(std::istream& input)
{
    auto length = word(input);
    if (length > 1024 * 1024)
        throw std::runtime_error("Unexpected text length");
    std::string result(length, '\0');
    if (!input.read(result.data(), length))
        throw std::runtime_error("Truncated UTF-8 text");
    return result;
}

void put(std::ostream& out, std::uint32_t value)
{
    for (unsigned shift = 0; shift < 32; shift += 8)
        out.put(static_cast<char>((value >> shift) & 255));
}

void check(wchar_t** argv)
{
    const std::filesystem::path expected(argv[1]);
    HMODULE module = GetModuleHandleW(expected.filename().c_str());
    wchar_t loaded[32768];
    DWORD len = module ? GetModuleFileNameW(module, loaded, static_cast<DWORD>(std::size(loaded))) : 0;
    if (!len || len >= std::size(loaded) || !std::filesystem::equivalent(expected, loaded))
        throw std::runtime_error("The process did not import the requested world DLL");
    auto gpt = cv::dnn::Tokenizer::load(std::filesystem::path(argv[2]).u8string());
    auto bert = cv::dnn::Tokenizer::load(std::filesystem::path(argv[3]).u8string());
    std::ifstream input(std::filesystem::path(argv[4]), std::ios::binary);
    if (word(input) != 0x31544b4f)
        throw std::runtime_error("Unknown tokenizer fixture");
    auto cases = word(input);
    if (!cases || cases > 4096)
        throw std::runtime_error("Unexpected tokenizer case count");
    std::ofstream out(std::filesystem::path(argv[5]), std::ios::binary | std::ios::trunc);
    if (!out)
        throw std::runtime_error("Cannot open observed output");
    put(out, cases);
    for (std::uint32_t i = 0; i < cases; ++i) {
        auto family = word(input);
        if (family > 1)
            throw std::runtime_error("Unexpected tokenizer family");
        auto& model = family ? bert : gpt;
        auto tokens = model.encode(text(input));
        if (tokens.size() > 1024 * 1024)
            throw std::runtime_error("Unexpected output token count");
        put(out, static_cast<std::uint32_t>(tokens.size()));
        for (auto id : tokens) {
            if (id < 0)
                throw std::runtime_error("Unexpected negative token ID");
            put(out, static_cast<std::uint32_t>(id));
        }
        auto decode = word(input);
        if (decode > 1)
            throw std::runtime_error("Unknown decode mode");
        if (decode) {
            auto result = model.decode(tokens);
            if (result.size() > 1024 * 1024)
                throw std::runtime_error("Unexpected decoded length");
            put(out, static_cast<std::uint32_t>(result.size()));
            out.write(result.data(), result.size());
        }
    }
    if (input.peek() != std::char_traits<char>::eof())
        throw std::runtime_error("Unexpected trailing tokenizer fixture data");
    out.close();
    if (!out)
        throw std::runtime_error("Could not save observed tokenizer output");
}
}

int wmain(int argc, wchar_t** argv)
{
    if (argc != 6) {
        std::fputs("Expected world DLL, GPT-2 config, BERT config, cases and observed output path.\n", stderr);
        return 2;
    }
    try { check(argv); }
    catch (const std::exception& e) { std::fprintf(stderr, "%s\n", e.what()); return 1; }
    std::puts("Observed installed tokenizer outputs written.");
}
