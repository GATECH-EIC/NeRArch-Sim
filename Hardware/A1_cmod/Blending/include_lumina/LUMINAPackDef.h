#ifndef LUMINAPackDef_H
#define LUMINAPackDef_H

#include <ac_std_float.h>
#include <systemc.h>
#include <nvhls_module.h>
#include <ac_float.h>
#include <ac_fixed.h>
#include <nvhls_marshaller.h>
#include <nvhls_int.h>
#include <nvhls_types.h>
#include "auto_gen_fields.h"

#define USE_FLOAT

typedef ac_std_float<16, 5> FP16_TYPE;
typedef ac_std_float<32, 8> FP32_TYPE;

/*** NRU Configuration ***/
#define NRU_ARRAY_ROWS 8
#define NRU_ARRAY_COLS 8
#define NUM_NRUS (NRU_ARRAY_ROWS * NRU_ARRAY_COLS)  // 64
#define PES_PER_NRU 4
#define TOTAL_PES (NUM_NRUS * PES_PER_NRU)           // 256
#define ALPHA_THRESHOLD FP16_TYPE(1.0/255.0)
#define RECORD_LENGTH 5
#define TILE_SIZE 16

/*** LuminCache Configuration ***/
#define CACHE_WAYS 4
#define CACHE_SETS 1024
#define CACHE_TAG_BYTES 10    // 5 Gaussian IDs × 16 bits
#define CACHE_VALUE_BYTES 6   // RGB × FP16

/*** RGB Color Type ***/
class LUMINA_RGB_TYPE : public nvhls_message {
public:
    FP16_TYPE r;
    FP16_TYPE g;
    FP16_TYPE b;
    AUTO_GEN_FIELD_METHODS((r, g, b))
};

/*** Gaussian Feature (compact, post-preprocessing) ***/
class GAUSSIAN_COMPACT_TYPE : public nvhls_message {
public:
    FP16_TYPE mean_x;       // projected 2D mean
    FP16_TYPE mean_y;
    FP16_TYPE conic_x;      // 2D covariance (3 unique values)
    FP16_TYPE conic_y;
    FP16_TYPE conic_z;
    FP16_TYPE opacity;
    LUMINA_RGB_TYPE color;
    AUTO_GEN_FIELD_METHODS((mean_x, mean_y, conic_x, conic_y, conic_z, opacity, color))
};

/*** NRU Input Type ***/
class NRU_IN_TYPE : public nvhls_message {
public:
    FP16_TYPE pixel_x;
    FP16_TYPE pixel_y;
    GAUSSIAN_COMPACT_TYPE gaussian;
    bool last_gaussian;
    AUTO_GEN_FIELD_METHODS((pixel_x, pixel_y, gaussian, last_gaussian))
};

/*** NRU Output Type ***/
class NRU_OUT_TYPE : public nvhls_message {
public:
    LUMINA_RGB_TYPE pixel_color;
    bool valid;
    AUTO_GEN_FIELD_METHODS((pixel_color, valid))
};

/*** Alpha Record for Cache Lookup ***/
class ALPHA_RECORD_TYPE : public nvhls_message {
public:
    ac_int<16, false> gaussian_ids[RECORD_LENGTH];
    AUTO_GEN_FIELD_METHODS((gaussian_ids))
};

/*** Cache Lookup Result ***/
class CACHE_RESULT_TYPE : public nvhls_message {
public:
    bool hit;
    LUMINA_RGB_TYPE cached_color;
    AUTO_GEN_FIELD_METHODS((hit, cached_color))
};

/*** Temporal Culling Types (4DGS) ***/
class GAUSSIAN_4D_TYPE : public nvhls_message {
public:
    FP16_TYPE x, y, z, t;
    FP16_TYPE t_min, t_max;  // temporal extent
    AUTO_GEN_FIELD_METHODS((x, y, z, t, t_min, t_max))
};

class TEMPORAL_CULL_OUT_TYPE : public nvhls_message {
public:
    FP16_TYPE x, y, z;
    bool valid;
    AUTO_GEN_FIELD_METHODS((x, y, z, valid))
};

#endif // LUMINAPackDef_H
