#pragma once
#include <fstream>
#include <ostream>

bool emit(std::ostream& out);

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::ofstream out(argv[1], std::ios::binary | std::ios::trunc);
    if (!out || !emit(out)) return 3;
    out.close();
    return out.fail() ? 4 : 0;
}
