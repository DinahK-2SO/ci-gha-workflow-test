#include "Utils.h"
#include "Model.h"
#include "RobustMatcher.h"
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace fs=std::filesystem;

static void require(bool test,const char* message)
{
    if (!test) throw std::runtime_error(message);
}

int main(int argc,char** argv)
{
    try {
        require(argc==3,"Usage: pnp_object_check <pinned box.ply> <new directory>");
        fs::path out=argv[2];
        require(fs::create_directory(out),"Use a new local result directory");
        Mesh mesh;
        mesh.load(argv[1]);
        const auto faces=mesh.getTrianglesList();
        require(mesh.getNumVertices()==8 && faces.size()==12 && faces.front()==std::vector<int>({5,1,0}) &&
                std::abs(mesh.getVertex(7).z-7.5f)<1e-5f,"Original cube mesh differs");
        ModelRegistration reg;
        reg.setNumMax(2);
        reg.registerPoint({2,3},{1,2,4});
        require(reg.is_registrable() && reg.getNumRegist()==1,"Registration count differs");
        reg.registerPoint({5,7},{3,6,9});
        require(!reg.is_registrable() && reg.get_points3d()[1]==cv::Point3f(3,6,9),"Registered geometry differs");
        reg.reset();
        require(reg.getNumRegist()==0 && reg.get_points2d().empty() && reg.get_points3d().empty(),"Registration reset failed");
        Model model;
        model.add_correspondence({2,3},{1,2,4});
        model.add_keypoint(cv::KeyPoint(2.f,3.f,1.f));
        cv::Mat1b descriptor(1,3);
        descriptor(0,0)=7; descriptor(0,1)=19; descriptor(0,2)=41;
        model.add_descriptor(descriptor);
        model.set_trainingImagePath("generated-input");
        model.save((out/"model.yml").string());
        Model loaded;
        loaded.load((out/"model.yml").string());
        require(loaded.get_points3d()==std::vector<cv::Point3f>({{1,2,4}}) && loaded.get_numDescriptors()==1 &&
                cv::norm(loaded.get_descriptors(),descriptor,cv::NORM_INF)==0 && loaded.get_keypoints().size()==1 &&
                loaded.get_trainingImagePath()=="generated-input","Original model round trip failed");
        const double intrinsics[]={2,3,10,20};
        PnPProblem pose(intrinsics);
        cv::Mat eye=cv::Mat::eye(3,3,CV_64F), zero=cv::Mat::zeros(3,1,CV_64F);
        pose.set_P_matrix(eye,zero);
        const auto point=pose.backproject3DPoint({2,4,2});
        require(point==cv::Point2f(12,26) && cv::norm(euler2rot(rot2euler(eye)),eye,cv::NORM_INF)<1e-12,
                "Projection or rotation reference differs");
        cv::Mat1d delta(3,1);delta(0,0)=3;delta(1,0)=4;delta(2,0)=0;
        require(get_translation_error(delta,zero)==5,"Translation error differs");
        RobustMatcher matcher;
        matcher.setRatio(.7f);
        std::vector<std::vector<cv::DMatch>> matches{
            {{0,0,1.f},{0,1,4.f}},{{1,0,3.f},{1,1,4.f}},{{2,0,1.f}}};
        require(matcher.ratioTest(matches)==2 && matches[0].size()==2 &&
                matches[1].empty() && matches[2].empty(),"Ratio filtering differs");
        std::ofstream receipt(out/"checks.tsv");
        receipt.exceptions(std::ios::badbit|std::ios::failbit);
        receipt << "mesh\t" << mesh.getNumVertices() << '\t' << faces.size() << "\nprojection\t"
                << point.x << '\t' << point.y << "\ntranslation\t" << get_translation_error(delta,zero)
                << "\nkept_matches\t" << matches[0].size() << '\n';
        receipt.close();
        std::cout << "All six actual tutorial helpers passed fixed headless checks\n";
        return 0;
    } catch (const std::exception& e) {std::cerr << e.what() << '\n';return 1;}
}
