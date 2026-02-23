#ifndef ARC_DECRYPT_H
#define ARC_DECRYPT_H

#include <cstdint>
#include <cstring>
#include <immintrin.h>

// Rotate left 32-bit
static inline uint32_t rol32(uint32_t v, int shift) {
    return (v << shift) | (v >> (32 - shift));
}

// Rotate left 64-bit
static inline uint64_t rol64(uint64_t v, int shift) {
    return (v << shift) | (v >> (64 - shift));
}

// Combined rotation: rol32(v, a) then shift result
// Python: rot32(v6_lo, 17, 15) means something like nested rotation
static inline uint64_t rot32_combined(uint64_t v, int shift1, int shift2) {
    uint32_t lo = (uint32_t)v;
    lo = rol32(lo, shift1);
    return rol64((uint64_t)lo, shift2);
}

/**
 * Decrypt GameInstance pointer from UWorld
 *
 * Jan 20, 2026 PATCH version (from forum pg58 #1154):
 *   - Input: UWorld + 0x2A0 (was 0x2E0)
 *   - Key: base + 0xAF231F0 (was 0xAF0C930)
 *   - Rotation: 16-bit ROL by 2 (was 32-bit ROL by 17)
 *   - XOR constant: 0x1554577E835E9F4 (was 0x4834C6DEA02581C7)
 *
 * @param encrypted_data  16 bytes from UWorld + 0x2A0
 * @param shuffle_mask    16 bytes from BASE + 0xAF231F0
 * @param uworld_addr     UWorld address (for special case: if result == constant, return uworld)
 * @return Decrypted GameInstance pointer
 */
static inline uint64_t decrypt_game_instance(const uint8_t* encrypted_data, const uint8_t* shuffle_mask, uint64_t uworld_addr = 0) {
    __m128i data = _mm_loadu_si128((const __m128i*)encrypted_data);
    __m128i mask = _mm_loadu_si128((const __m128i*)shuffle_mask);

    // PSHUFB - shuffle bytes according to mask
    __m128i shuffled = _mm_shuffle_epi8(data, mask);

    // Jan 20: 16-bit ROL by 2 (operates on each 16-bit element independently)
    __m128i rotated = _mm_or_si128(
        _mm_slli_epi16(shuffled, 2),
        _mm_srli_epi16(shuffled, 14)
    );

    // Extract low 64 bits
    uint64_t v6 = _mm_cvtsi128_si64(rotated);

    // Jan 20 XOR constant
    constexpr uint64_t kConst = 0x1554577E835E9F4ULL;

    // Special case: if result equals constant, return uworld itself
    if (v6 == kConst && uworld_addr != 0) {
        return uworld_addr;
    }

    return v6 ^ kConst;
}

/**
 * Decrypt bone array pointer from SkeletalMeshComponent
 *
 * Python equivalent:
 *   tmp1 = read_m128i(BASE + 0xA98E900)
 *   tmp2 = read_m128i(mesh + 0x7C0)
 *   v7 = (tmp2[0], 0)  # loadl_epi64
 *   rotated = mm_or_si128(mm_slli_epi32(v7, 0x14), mm_srli_epi32(v7, 0xC))
 *   v8 = mm_xor_si128(rotated, tmp1)
 *   v9_parts = mm_or_si128(mm_slli_epi16(v8, 0xC), mm_srli_epi16(v8, 4))
 *   v9_base = v9_parts[0]
 *   offset_val = read_u32(mesh + 0x7F8 + 0x10)
 *   bone_array_ptr = v9_base + 16 * offset_val + 0xD0
 *
 * @param key_data       16 bytes from BASE + 0xA98E900
 * @param mesh_data      16 bytes from mesh + 0x7C0
 * @param offset_val     uint32 from mesh + 0x808
 * @return Decrypted bone array pointer
 */
static inline uint64_t decrypt_bone_array(const uint8_t* key_data, const uint8_t* mesh_data, uint32_t offset_val) {
    __m128i tmp1 = _mm_loadu_si128((const __m128i*)key_data);

    // loadl_epi64 - load low 64 bits, zero high 64 bits
    __m128i v7 = _mm_loadl_epi64((const __m128i*)mesh_data);

    // Rotate 32-bit elements: (v7 << 0x14) | (v7 >> 0xC)
    __m128i sll = _mm_slli_epi32(v7, 0x14);
    __m128i srl = _mm_srli_epi32(v7, 0xC);
    __m128i rotated = _mm_or_si128(sll, srl);

    // XOR with key
    __m128i v8 = _mm_xor_si128(rotated, tmp1);

    // Rotate 16-bit elements: (v8 << 0xC) | (v8 >> 4)
    __m128i sll16 = _mm_slli_epi16(v8, 0xC);
    __m128i srl16 = _mm_srli_epi16(v8, 4);
    __m128i v9 = _mm_or_si128(sll16, srl16);

    // Extract low 64 bits as base
    uint64_t v9_base = _mm_cvtsi128_si64(v9);

    // Calculate final pointer
    return v9_base + 16 * offset_val + 0xD0;
}

/**
 * Decrypt FName index
 *
 * Python equivalent:
 *   v = fname_index & 0xFFFFFFFF
 *   v = rol64(v, 46)
 *   v ^= xor_key_low
 *   v = rol64(v, 21)
 *   return v & 0xFFFFFFFF
 *
 * @param fname_index    Encrypted FName index
 * @param xor_key_low    Low 64 bits of XOR key from BASE + 0xA9BCDA0
 * @return Decrypted FName index
 */
static inline uint32_t decrypt_fname_index(uint32_t fname_index, uint64_t xor_key_low) {
    uint64_t v = fname_index;
    v = rol64(v, 46);
    v ^= xor_key_low;
    v = rol64(v, 21);
    return (uint32_t)v;
}

/**
 * Decode FName string in-place (stream cipher based on FNV-1a)
 *
 * WARNING: This algorithm may be outdated. The Jan 22, 2026 forum posts show
 * a different FName decryption using a 64-entry KeyTable at base+0xD9B8930:
 *   - ANSI: buf[i] ^= (KeyTable[i & 0x3F] >> 3)
 *   - Wide: wbuf[i] ^= KeyTable[i & 0x3F]
 * See forum-posts-analysis.md section 3.9 for the complete algorithm.
 *
 * This function uses an older FNV-1a based approach that may not work with
 * current game versions.
 *
 * @param buf       Buffer containing encrypted string (modified in-place)
 * @param max_len   Maximum length to process
 * @return Length of decoded string
 */
static inline size_t decode_fname_inplace(uint8_t* buf, size_t max_len) {
    if (!buf || max_len == 0) return 0;

    constexpr uint32_t FNV_PRIME = 16777619;
    constexpr uint32_t FNV_SEED = (uint32_t)(-1584397723);  // Legacy constant

    uint32_t v11 = 0;
    size_t i;

    for (i = 0; i < max_len; i++) {
        uint8_t byte_val = buf[i];
        if (byte_val == 0) break;

        // FNV-1a based hash stream
        uint32_t inner_term = (FNV_PRIME * v11 + FNV_SEED) & 0xFFFFFFFF;
        uint32_t rotated = rol32(inner_term, 15);
        v11 = (FNV_PRIME * (v11 + rotated)) & 0xFFFFFFFF;

        // XOR with low 5 bits of hash state
        uint8_t xor_mask = v11 & 0x1F;
        uint8_t v13 = byte_val ^ xor_mask;

        // Character class transformations
        // These map between different ASCII ranges
        int8_t v14 = 0;
        if ((uint32_t)(v13 - 80) < 0x2F) v14 = -47;
        if ((uint32_t)(v13 - 33) < 0x2F) v14 = 47;

        int16_t v15 = v13 + v14 - 48;
        int16_t v16 = v13 + v14 - 53;
        int16_t v17 = v13 + v14;

        int8_t v18;
        if ((uint32_t)v16 >= 5) {
            v18 = -5;
        } else {
            v18 = 0;
        }
        if ((uint32_t)v15 < 5) {
            v18 = 5;
        }

        int16_t v19 = v17 + v18;

        int8_t v20 = 0;
        if ((uint32_t)(v18 + v17 - 110) < 0xD) v20 = -13;
        if ((uint32_t)(v17 + v18 - 97) < 0xD) v20 = 13;

        int16_t v21 = v19 + v20;

        int8_t v22 = 0;
        if ((uint32_t)(v20 + v19 - 78) < 0xD) v22 = -13;
        if ((uint32_t)(v19 + v20 - 65) < 0xD) v22 = 13;

        int8_t v23 = 0;
        if ((uint32_t)(v22 + v21 - 58) < 6) v23 = -6;
        if ((uint32_t)(v21 + v22 - 52) < 6) v23 = 6;

        buf[i] = (uint8_t)(v21 + v22 + v23);
    }

    return i;
}

/**
 * Generic pointer decryption using PSHUFB pattern
 * Used for various encrypted pointers in UE5 with Theia
 *
 * @param encrypted     16 bytes of encrypted data
 * @param shuffle_mask  16 bytes shuffle mask
 * @param xor_key       64-bit XOR key to apply after shuffle
 * @param rot1          First rotation amount (32-bit)
 * @param rot2          Second rotation amount (64-bit)
 * @return Decrypted pointer value
 */
static inline uint64_t decrypt_ptr_pshufb(
    const uint8_t* encrypted,
    const uint8_t* shuffle_mask,
    uint64_t xor_key,
    int rot1,
    int rot2
) {
    __m128i data = _mm_loadu_si128((const __m128i*)encrypted);
    __m128i mask = _mm_loadu_si128((const __m128i*)shuffle_mask);

    __m128i shuffled = _mm_shuffle_epi8(data, mask);
    uint64_t v = _mm_cvtsi128_si64(shuffled);

    if (rot1 > 0) {
        uint32_t lo = (uint32_t)v;
        lo = rol32(lo, rot1);
        v = lo;
    }
    if (rot2 > 0) {
        v = rol64(v, rot2);
    }

    return v ^ xor_key;
}

/**
 * Validate pointer - check if it looks like a valid userspace pointer
 */
static inline bool is_valid_ptr(uint64_t ptr) {
    // Userspace pointers on x86_64 Linux are typically in this range
    // Game pointers are usually in 0x140000000 - 0x7FFFFFFFFFFF range
    return ptr >= 0x10000 && ptr < 0x7FFFFFFFFFFFULL;
}

/**
 * Validate pointer for UE5 game objects (narrower range)
 */
static inline bool is_valid_game_ptr(uint64_t ptr) {
    // UE5 objects typically allocated in a specific range
    return ptr >= 0x100000000ULL && ptr < 0x800000000000ULL;
}

#endif // ARC_DECRYPT_H
