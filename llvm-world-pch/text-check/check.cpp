#include <opencv2/imgproc.hpp>

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

struct Render {
    cv::Mat pixels;
    cv::Rect metrics, ink;
    cv::Point cursor;
    int count;
};

static Render render(cv::FontFace& face, const std::string& text)
{
    cv::Mat image(128, 512, CV_8UC1, cv::Scalar(0));
    const cv::Point origin(16, 72);
    const auto metrics = cv::getTextSize(image.size(), text, origin, face, 36, 0);
    const auto cursor = cv::putText(image, text, origin, cv::Scalar(255), face, 36, 0);
    int count = 0, left = image.cols, top = image.rows, right = -1, bottom = -1;
    for (int y = 0; y < image.rows; ++y) {
        const auto* row = image.ptr<unsigned char>(y);
        for (int x = 0; x < image.cols; ++x) if (row[x]) {
            ++count;
            left = std::min(left, x); right = std::max(right, x);
            top = std::min(top, y); bottom = std::max(bottom, y);
        }
    }
    if (metrics.width <= 0 || metrics.height <= 0 || cursor.x <= origin.x || count == 0 ||
        left <= 0 || top <= 0 || right >= image.cols - 1 || bottom >= image.rows - 1)
        throw std::runtime_error("Missing or clipped public font raster or measurements");
    const cv::Rect ink(left, top, right - left + 1, bottom - top + 1);
    return {image, metrics, ink, cursor, count};
}

static void setWeight(cv::FontFace& face, int weight)
{
    constexpr int tag = 'w' | ('g' << 8) | ('h' << 16) | ('t' << 24);
    const int fixed = weight * 65536;
    std::vector<int> axes;
    if (!face.setInstance({tag, fixed}) || !face.getInstance(axes) || (axes.size() % 2) != 0)
        throw std::runtime_error("Could not set and read the embedded font instance");
    for (std::size_t i = 0; i < axes.size(); i += 2)
        if (axes[i] == tag && axes[i+1] == fixed) return;
    throw std::runtime_error("The embedded font's weight axis did not change");
}

static void save(const std::filesystem::path& dir, std::ostream& meta, const char* name, const Render& r)
{
    std::ofstream out(dir / (std::string(name) + ".gray"), std::ios::binary);
    out.write(reinterpret_cast<const char*>(r.pixels.data), static_cast<std::streamsize>(r.pixels.total()));
    out.close();
    if (!out) throw std::runtime_error("Could not save complete raster");
    meta << name << '\t' << r.metrics.x << ',' << r.metrics.y << ',' << r.metrics.width << ',' << r.metrics.height
         << '\t' << r.ink.x << ',' << r.ink.y << ',' << r.ink.width << ',' << r.ink.height
         << '\t' << r.cursor.x << ',' << r.cursor.y << '\t' << r.count << '\n';
}

int main(int argc, char** argv)
{
    if (argc != 2 || std::filesystem::exists(argv[1])) {
        std::cerr << "Usage: shaping_check <new output directory>\n";
        return 2;
    }
    cv::setNumThreads(1);
    cv::FontFace face;
    if (!face.set("sans")) throw std::runtime_error("Embedded sans font not available");
    setWeight(face, 400);
    const auto regular = render(face, "office AV");
    setWeight(face, 700);
    const auto bold = render(face, "office AV");
    setWeight(face, 400);
    const auto restored = render(face, "office AV");
    const auto combining = render(face, "Cafe\xCC\x81");
    if (cv::norm(regular.pixels, bold.pixels, cv::NORM_INF) == 0 ||
        cv::norm(regular.pixels, restored.pixels, cv::NORM_INF) != 0 ||
        regular.metrics != restored.metrics || regular.ink != restored.ink || regular.cursor != restored.cursor)
        throw std::runtime_error("Font weight did not distinguish or restore the raster and metrics");
    const std::filesystem::path dir(argv[1]);
    if (!std::filesystem::create_directory(dir)) throw std::runtime_error("Output directory must be new");
    std::ofstream meta(dir / "metrics.tsv", std::ios::binary);
    save(dir, meta, "regular", regular);
    save(dir, meta, "bold", bold);
    save(dir, meta, "restored", restored);
    save(dir, meta, "combining", combining);
    meta.close();
    if (!meta) throw std::runtime_error("Could not save metrics");
    std::cout << "Embedded font shaping, raster, changed/restored weight and metrics OK\n";
}
