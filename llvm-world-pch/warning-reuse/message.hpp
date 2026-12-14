#pragma once
#include <string>
#include <vector>

class Message
{
public:
    virtual ~Message()=default;
    virtual std::string name() const=0;
    virtual int evaluate(const std::vector<int>& values) const=0;
};

class SmallMessage final : public Message
{
public:
    std::string name() const override;
    int evaluate(const std::vector<int>& values) const;
};
