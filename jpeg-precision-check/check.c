#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <jpeglib.h>

enum { width = 17, height = 11 };

static void require(int ok, const char* message)
{
    if (!ok) {
        fprintf(stderr, "%s\n", message);
        exit(EXIT_FAILURE);
    }
}

static unsigned sample(unsigned x, unsigned y, unsigned maxval)
{
    if (x == 0 && y == 0) return 0;
    if (x == width - 1 && y == height - 1) return maxval;
    return (3 + 1543*x + 8059*y + 271*x*y) & maxval;
}

int main(int argc, char** argv)
{
    require(argc == 3, "Usage: jpeg_precision_check <8|12|16> <new JPEG filename>");
    int bits = !strcmp(argv[1], "8") ? 8 : !strcmp(argv[1], "12") ? 12 : !strcmp(argv[1], "16") ? 16 : 0;
    require(bits != 0, "Select a supported public scanline precision");
    unsigned maxval = (1u << bits) - 1u;
    struct jpeg_compress_struct c;
    struct jpeg_decompress_struct d;
    struct jpeg_error_mgr encode_error, decode_error;
    unsigned char* compressed = NULL;
    unsigned long length = 0, sum = 0;
    JSAMPLE bytes[width];
    J12SAMPLE twelve[width];
    J16SAMPLE sixteen[width];
    JSAMPROW r8 = bytes;
    J12SAMPROW r12 = twelve;
    J16SAMPROW r16 = sixteen;

    c.err = jpeg_std_error(&encode_error);
    jpeg_create_compress(&c);
    jpeg_mem_dest(&c, &compressed, &length);
    c.image_width = width;
    c.image_height = height;
    c.input_components = 1;
    c.in_color_space = JCS_GRAYSCALE;
    c.data_precision = bits;
    jpeg_set_defaults(&c);
    jpeg_enable_lossless(&c, 1, 0);
    jpeg_start_compress(&c, TRUE);
    while (c.next_scanline < c.image_height) {
        for (unsigned x = 0; x < width; ++x) {
            unsigned v = sample(x, c.next_scanline, maxval);
            if (bits == 8) bytes[x] = (JSAMPLE)v;
            else if (bits == 12) twelve[x] = (J12SAMPLE)v;
            else sixteen[x] = (J16SAMPLE)v;
        }
        JDIMENSION n = bits == 8 ? jpeg_write_scanlines(&c, &r8, 1) :
                       bits == 12 ? jpeg12_write_scanlines(&c, &r12, 1) : jpeg16_write_scanlines(&c, &r16, 1);
        require(n == 1, "The encoder did not consume one full row");
    }
    jpeg_finish_compress(&c);
    jpeg_destroy_compress(&c);
    require(compressed && length > 4 && compressed[0] == 255 && compressed[1] == 216 &&
            compressed[length - 2] == 255 && compressed[length - 1] == 217, "Incomplete JPEG output");

    d.err = jpeg_std_error(&decode_error);
    jpeg_create_decompress(&d);
    jpeg_mem_src(&d, compressed, length);
    require(jpeg_read_header(&d, TRUE) == JPEG_HEADER_OK && d.data_precision == bits, "Encoded precision changed");
    d.out_color_space = JCS_GRAYSCALE;
    require(jpeg_start_decompress(&d) && d.output_width == width && d.output_height == height &&
            d.output_components == 1, "Decoded image geometry differs");
    while (d.output_scanline < d.output_height) {
        unsigned y = d.output_scanline;
        /* Poison the selected destination: an unwritten row must not inherit the last encoder row. */
        memset(bits == 8 ? (void*)bytes : bits == 12 ? (void*)twelve : (void*)sixteen, 0xa5,
               bits == 8 ? sizeof(bytes) : bits == 12 ? sizeof(twelve) : sizeof(sixteen));
        JDIMENSION n = bits == 8 ? jpeg_read_scanlines(&d, &r8, 1) :
                       bits == 12 ? jpeg12_read_scanlines(&d, &r12, 1) : jpeg16_read_scanlines(&d, &r16, 1);
        require(n == 1, "The decoder did not return one full row");
        for (unsigned x = 0; x < width; ++x) {
            unsigned value = bits == 8 ? bytes[x] : bits == 12 ? (unsigned)twelve[x] : sixteen[x];
            require(value == sample(x, y, maxval), "Lossless sample differs from the original");
            sum += value;
        }
    }
    require(jpeg_finish_decompress(&d), "Could not finish the original decoder");
    jpeg_destroy_decompress(&d);
    FILE* file = fopen(argv[2], "wbx");
    require(file != NULL, "Supply a new writable output filename");
    require(fwrite(compressed, 1, length, file) == length && fclose(file) == 0, "Could not save complete JPEG");
    free(compressed);
    printf("%d bits: %d lossless samples, sum %lu\n", bits, width * height, sum);
    return EXIT_SUCCESS;
}
