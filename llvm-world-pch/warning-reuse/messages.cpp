#include "message.hpp"
#include "api.hpp"
#include <algorithm>
#include <memory>

std::string SmallMessage::name() const
{
    return "small";
}

int SmallMessage::evaluate(const std::vector<int>& values) const
{
    int n=0;
    for (int v:values) n+=v*v;
    return with_bias(n);
}

int message_value(int input)
{
    std::unique_ptr<Message> message=std::make_unique<SmallMessage>();
    std::vector<int> values{3,input,-2};
    std::sort(values.begin(),values.end());
    return message->name()=="small" ? message->evaluate(values) : -1;
}
