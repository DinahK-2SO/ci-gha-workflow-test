#include "opencv-onnx.pb.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

namespace fs=std::filesystem;
namespace onnx=opencv_onnx;

static void require(bool test,const char* message)
{
    if (!test) throw std::runtime_error(message);
}

static void tensor(onnx::ValueInfoProto* value,const char* name)
{
    value->set_name(name);
    auto* t=value->mutable_type()->mutable_tensor_type();
    t->set_elem_type(onnx::TensorProto::FLOAT);
    t->mutable_shape()->add_dim()->set_dim_value(1);
    t->mutable_shape()->add_dim()->set_dim_value(3);
}

int main(int argc,char** argv)
{
    try {
        require(argc==2,"Usage: schema_message_check <new directory>");
        fs::path out=argv[1];
        require(fs::create_directory(out),"Use a new local directory");
        onnx::ModelProto model;
        model.set_ir_version(7);
        model.set_producer_name("schema-check");
        model.add_opset_import()->set_version(13);
        auto* graph=model.mutable_graph();
        graph->set_name("typed_add");
        tensor(graph->add_input(),"x");
        tensor(graph->add_output(),"y");
        auto* w=graph->add_initializer();
        w->set_name("bias"); w->set_data_type(onnx::TensorProto::FLOAT);
        w->add_dims(1); w->add_dims(3);
        w->add_float_data(.25f);w->add_float_data(1.5f);w->add_float_data(-.75f);
        auto* node=graph->add_node();
        node->set_name("checked_add"); node->set_op_type("Add");
        node->add_input("x"); node->add_input("bias"); node->add_output("y");
        std::string bytes;
        require(model.SerializeToString(&bytes) && !bytes.empty() && bytes.size()==model.ByteSizeLong(),
                "Could not serialize the valid model");
        onnx::ModelProto copy;
        require(copy.ParseFromString(bytes) && copy.ir_version()==7 && copy.opset_import_size()==1 &&
                copy.opset_import(0).version()==13 && copy.graph().input_size()==1 && copy.graph().output_size()==1 &&
                copy.graph().node_size()==1 && copy.graph().node(0).input(1)=="bias" &&
                copy.graph().output(0).type().tensor_type().shape().dim(1).dim_value()==3 &&
                copy.graph().initializer_size()==1 && copy.graph().initializer(0).float_data_size()==3 &&
                copy.graph().initializer(0).float_data(2)==-.75f, "Generated schema round trip differs");
        std::string again;
        require(copy.SerializeToString(&again) && again==bytes,"Valid model did not reserialize identically");
        std::ofstream file(out/"model.onnx",std::ios::binary);
        file.exceptions(std::ios::badbit|std::ios::failbit);
        file.write(bytes.data(),static_cast<std::streamsize>(bytes.size()));file.close();
        std::cout << "Generated schema fields and serialized model verified\n";
        return 0;
    } catch (const std::exception& e) {std::cerr << e.what() << '\n';return 1;}
}
