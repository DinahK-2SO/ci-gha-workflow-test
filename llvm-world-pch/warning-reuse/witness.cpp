struct Original
{
    virtual int tag() const=0;
    virtual int count() const=0;
};

struct Written final : Original
{
    int tag() const override { return 7; }
    int count() const { return 2; }
};

int warning_witness() { return Written{}.count(); }
