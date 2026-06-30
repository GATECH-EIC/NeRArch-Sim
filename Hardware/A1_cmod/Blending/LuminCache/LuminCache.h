#ifndef LUMINA_LUMINCACHE_H
#define LUMINA_LUMINCACHE_H

#include "LUMINAPackDef.h"
#include <ac_channel.h>
#include <nvhls_connections.h>

// LuminCache: Radiance cache for Lumina accelerator
// 4-way set-associative, 4×1024 entries, pseudo-LRU replacement.
//
// Tag: concatenation of first k=5 significant Gaussian IDs (bits 3-18 each)
// Value: RGB pixel color (FP16 × 3 = 6 bytes)
//
// On cache hit: output cached color directly (skip backend computation)
// On cache miss: pass through to NRU backend for full color integration
// After computation: update cache with new tag-value pair

#pragma hls_design block
class LuminCache : public match::Module {
    SC_HAS_PROCESS(LuminCache);
public:
    Connections::In<ALPHA_RECORD_TYPE>  LookupRequest;
    Connections::Out<CACHE_RESULT_TYPE> LookupResult;
    Connections::In<LUMINA_RGB_TYPE>    UpdateValue;
    Connections::In<ALPHA_RECORD_TYPE>  UpdateTag;

    LuminCache(sc_module_name name) : match::Module(name),
                                      LookupRequest("LookupRequest"),
                                      LookupResult("LookupResult"),
                                      UpdateValue("UpdateValue"),
                                      UpdateTag("UpdateTag") {
        SC_THREAD(Lookup);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);

        SC_THREAD(Update);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);
    }

private:
    // Cache storage: tags and values
    // tag[way][set] = ALPHA_RECORD_TYPE (5 Gaussian IDs)
    // value[way][set] = LUMINA_RGB_TYPE
    // lru[set] = 2-bit pseudo-LRU state
    ALPHA_RECORD_TYPE tag_array[CACHE_WAYS][CACHE_SETS];
    LUMINA_RGB_TYPE   value_array[CACHE_WAYS][CACHE_SETS];
    ac_int<2, false>  lru_state[CACHE_SETS];
    bool              valid[CACHE_WAYS][CACHE_SETS];

    // Hash function: XOR-fold Gaussian IDs to get set index
    ac_int<10, false> compute_set_index(const ALPHA_RECORD_TYPE& record) {
        ac_int<16, false> hash = 0;
        #pragma hls_unroll
        for (int i = 0; i < RECORD_LENGTH; i++) {
            hash = hash ^ record.gaussian_ids[i];
        }
        return hash.slc<10>(0);  // 10-bit set index for 1024 sets
    }

    bool tags_match(const ALPHA_RECORD_TYPE& a, const ALPHA_RECORD_TYPE& b) {
        #pragma hls_unroll
        for (int i = 0; i < RECORD_LENGTH; i++) {
            if (a.gaussian_ids[i] != b.gaussian_ids[i]) return false;
        }
        return true;
    }

    void Lookup() {
        LookupRequest.Reset();
        LookupResult.Reset();
        wait();

        while (1) {
            wait();
            ALPHA_RECORD_TYPE req = LookupRequest.Pop();
            ac_int<10, false> set_idx = compute_set_index(req);

            CACHE_RESULT_TYPE result;
            result.hit = false;

            #pragma hls_unroll
            for (int way = 0; way < CACHE_WAYS; way++) {
                if (valid[way][set_idx] && tags_match(tag_array[way][set_idx], req)) {
                    result.hit = true;
                    result.cached_color = value_array[way][set_idx];
                    // Update LRU
                    lru_state[set_idx] = ac_int<2, false>(way);
                }
            }

            LookupResult.Push(result);
        }
    }

    void Update() {
        UpdateValue.Reset();
        UpdateTag.Reset();
        wait();

        while (1) {
            wait();
            ALPHA_RECORD_TYPE new_tag = UpdateTag.Pop();
            LUMINA_RGB_TYPE new_value = UpdateValue.Pop();
            ac_int<10, false> set_idx = compute_set_index(new_tag);

            // Pseudo-LRU: evict the least recently used way
            ac_int<2, false> evict_way = lru_state[set_idx];
            tag_array[evict_way][set_idx] = new_tag;
            value_array[evict_way][set_idx] = new_value;
            valid[evict_way][set_idx] = true;
        }
    }
};

#endif // LUMINA_LUMINCACHE_H
