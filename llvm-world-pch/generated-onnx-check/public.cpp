#include <opencv2/core.hpp>
#include <opencv2/dnn.hpp>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <vector>

namespace fs=std::filesystem;

static void require(bool test,const char* msg)
{
    if (!test) throw std::runtime_error(msg);
}

static void check(cv::dnn::Net net,std::ostream& out,const char* mode)
{
    require(!net.empty(),"The valid ONNX model did not import");
    net.setPreferableBackend(cv::dnn::DNN_BACKEND_OPENCV);
    net.setPreferableTarget(cv::dnn::DNN_TARGET_CPU);
    float data[]={1.f,-2.f,.5f};
    cv::Mat input(1,3,CV_32F,data);
    net.setInput(input,"x");
    cv::Mat result=net.forward();
    require(result.dims==2 && result.rows==1 && result.cols==3 && result.type()==CV_32F,"Wrong output type or shape");
    const float expected[]={1.25f,-.5f,-.25f};
    for (int i=0;i<3;++i) {
        const float v=result.at<float>(0,i);
        require(v==expected[i],"Incorrect public CPU tensor");
        std::uint32_t bits;
        static_assert(sizeof(bits)==sizeof(v),"ONNX FLOAT is binary32");
        std::memcpy(&bits,&v,sizeof(bits));
        out << mode << '\t' << i << '\t' << std::hex << std::setfill('0') << std::setw(8) << bits << '\n';
    }
}

int main(int argc,char** argv)
{
    try {
        require(argc==3,"Usage: public_onnx_check <valid model from schema_message_check> <new directory>");
        fs::path path=argv[1],out=argv[2];
        require(fs::create_directory(out),"Use a new local result directory");
        std::ifstream input(path,std::ios::binary);
        require(input.is_open(),"Missing local model");
        std::vector<uchar> bytes((std::istreambuf_iterator<char>(input)),{});
        require(!bytes.empty() && !input.bad(),"Could not read the complete input model");
        std::ofstream output(out/"tensor.tsv");
        output.exceptions(std::ios::badbit|std::ios::failbit);
        check(cv::dnn::readNetFromONNX(path.string()),output,"file");
        check(cv::dnn::readNetFromONNX(bytes),output,"memory");
        output.close();std::cout << "Both public import paths returned the exact CPU tensor\n";
        return 0;
    } catch (const std::exception& e) {std::cerr << e.what() << '\n';return 1;}
}
