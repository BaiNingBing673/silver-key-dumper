#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <wmmintrin.h>
#include <omp.h>

#define CHUNK (32u << 20)
#define PAGE_SZ 4096u

static inline void expand256(const unsigned char *k, __m128i rk[15]) {
    __m128i t1, t2, t3;
    rk[0] = _mm_loadu_si128((const __m128i *)(k));
    rk[1] = _mm_loadu_si128((const __m128i *)(k + 16));

    t1 = _mm_aeskeygenassist_si128(rk[1], 0x01); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[0], 4); rk[2] = _mm_xor_si128(rk[0], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[2] = _mm_xor_si128(rk[2], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[2] = _mm_xor_si128(rk[2], t3);
    rk[2] = _mm_xor_si128(rk[2], t2);

    t1 = _mm_aeskeygenassist_si128(rk[2], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[1], 4); rk[3] = _mm_xor_si128(rk[1], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[3] = _mm_xor_si128(rk[3], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[3] = _mm_xor_si128(rk[3], t3);
    rk[3] = _mm_xor_si128(rk[3], t2);

    t1 = _mm_aeskeygenassist_si128(rk[3], 0x02); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[2], 4); rk[4] = _mm_xor_si128(rk[2], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[4] = _mm_xor_si128(rk[4], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[4] = _mm_xor_si128(rk[4], t3);
    rk[4] = _mm_xor_si128(rk[4], t2);

    t1 = _mm_aeskeygenassist_si128(rk[4], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[3], 4); rk[5] = _mm_xor_si128(rk[3], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[5] = _mm_xor_si128(rk[5], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[5] = _mm_xor_si128(rk[5], t3);
    rk[5] = _mm_xor_si128(rk[5], t2);

    t1 = _mm_aeskeygenassist_si128(rk[5], 0x04); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[4], 4); rk[6] = _mm_xor_si128(rk[4], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[6] = _mm_xor_si128(rk[6], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[6] = _mm_xor_si128(rk[6], t3);
    rk[6] = _mm_xor_si128(rk[6], t2);

    t1 = _mm_aeskeygenassist_si128(rk[6], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[5], 4); rk[7] = _mm_xor_si128(rk[5], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[7] = _mm_xor_si128(rk[7], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[7] = _mm_xor_si128(rk[7], t3);
    rk[7] = _mm_xor_si128(rk[7], t2);

    t1 = _mm_aeskeygenassist_si128(rk[7], 0x08); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[6], 4); rk[8] = _mm_xor_si128(rk[6], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[8] = _mm_xor_si128(rk[8], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[8] = _mm_xor_si128(rk[8], t3);
    rk[8] = _mm_xor_si128(rk[8], t2);

    t1 = _mm_aeskeygenassist_si128(rk[8], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[7], 4); rk[9] = _mm_xor_si128(rk[7], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[9] = _mm_xor_si128(rk[9], t3);
    t3 = _mm_slli_si128(t3, 4);   rk[9] = _mm_xor_si128(rk[9], t3);
    rk[9] = _mm_xor_si128(rk[9], t2);

    t1 = _mm_aeskeygenassist_si128(rk[9], 0x10); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[8], 4); rk[10] = _mm_xor_si128(rk[8], t3);
    t3 = _mm_slli_si128(t3, 4);    rk[10] = _mm_xor_si128(rk[10], t3);
    t3 = _mm_slli_si128(t3, 4);    rk[10] = _mm_xor_si128(rk[10], t3);
    rk[10] = _mm_xor_si128(rk[10], t2);

    t1 = _mm_aeskeygenassist_si128(rk[10], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[9], 4); rk[11] = _mm_xor_si128(rk[9], t3);
    t3 = _mm_slli_si128(t3, 4);    rk[11] = _mm_xor_si128(rk[11], t3);
    t3 = _mm_slli_si128(t3, 4);    rk[11] = _mm_xor_si128(rk[11], t3);
    rk[11] = _mm_xor_si128(rk[11], t2);

    t1 = _mm_aeskeygenassist_si128(rk[11], 0x20); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[10], 4); rk[12] = _mm_xor_si128(rk[10], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[12] = _mm_xor_si128(rk[12], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[12] = _mm_xor_si128(rk[12], t3);
    rk[12] = _mm_xor_si128(rk[12], t2);

    t1 = _mm_aeskeygenassist_si128(rk[12], 0x00); t2 = _mm_shuffle_epi32(t1, 0xAA);
    t3 = _mm_slli_si128(rk[11], 4); rk[13] = _mm_xor_si128(rk[11], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[13] = _mm_xor_si128(rk[13], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[13] = _mm_xor_si128(rk[13], t3);
    rk[13] = _mm_xor_si128(rk[13], t2);

    t1 = _mm_aeskeygenassist_si128(rk[13], 0x40); t2 = _mm_shuffle_epi32(t1, 0xFF);
    t3 = _mm_slli_si128(rk[12], 4); rk[14] = _mm_xor_si128(rk[12], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[14] = _mm_xor_si128(rk[14], t3);
    t3 = _mm_slli_si128(t3, 4);     rk[14] = _mm_xor_si128(rk[14], t3);
    rk[14] = _mm_xor_si128(rk[14], t2);
}

static inline int is_valid_mount_pt(const unsigned char *out) {
    if (out[1] != 0 || out[2] != 0 || out[3] != 0) return 0;
    unsigned char slen = out[0];
    if (slen >= 10 && slen <= 250) {
        return out[4] == '.' && out[5] == '.' && out[6] == '/' &&
               out[7] == '.' && out[8] == '.' && out[9] == '/' &&
               out[10] == '.' && out[11] == '.' && out[12] == '/';
    }
    if (slen == 2) {
        return out[4] == '/' && out[5] == 0 &&
               out[6] == 1 && out[7] == 0 && out[8] == 0 && out[9] == 0;
    }
    return 0;
}

static int hex2bin(const char *s, unsigned char *out, int n) {
    for (int i = 0; i < n; i++) {
        unsigned v;
        if (sscanf(s + 2 * i, "%2x", &v) != 1) return 0;
        out[i] = (unsigned char)v;
    }
    return 1;
}

static inline int is_readable_protect(DWORD protect) {
    DWORD base = protect & 0xFF;
    if (protect & PAGE_GUARD) return 0;
    return base == PAGE_READONLY || base == PAGE_READWRITE ||
           base == PAGE_WRITECOPY || base == PAGE_EXECUTE_READ ||
           base == PAGE_EXECUTE_READWRITE || base == PAGE_EXECUTE_WRITECOPY;
}

static SIZE_T read_chunk_resilient(HANDLE h, unsigned long long addr, unsigned char *buf, SIZE_T n) {
    SIZE_T got = 0;
    if (ReadProcessMemory(h, (LPCVOID)addr, buf, n, &got) && got > 0) {
        return got;
    }
    // Fallback page-by-page to avoid skipping valid pages due to ERROR_PARTIAL_COPY (299)
    SIZE_T total_got = 0;
    for (SIZE_T p = 0; p < n; p += PAGE_SZ) {
        SIZE_T to_read = (n - p > PAGE_SZ) ? PAGE_SZ : (n - p);
        SIZE_T pgot = 0;
        if (ReadProcessMemory(h, (LPCVOID)(addr + p), buf + p, to_read, &pgot) && pgot > 0) {
            total_got = p + pgot;
        } else {
            memset(buf + p, 0, to_read);
        }
    }
    return total_got;
}

int main(int argc, char **argv) {
    if (argc >= 4 && strcmp(argv[1], "test") == 0) {
        unsigned char k[32], b[16];
        if (strlen(argv[2]) < 64 || strlen(argv[3]) < 32 ||
            !hex2bin(argv[2], k, 32) || !hex2bin(argv[3], b, 16)) {
            printf("bad args\n");
            return 1;
        }
        __m128i rk[15];
        expand256(k, rk);
        __m128i x = _mm_loadu_si128((const __m128i *)b);
        x = _mm_xor_si128(x, rk[14]);
        for (int r = 13; r > 0; r--) x = _mm_aesdec_si128(x, _mm_aesimc_si128(rk[r]));
        x = _mm_aesdeclast_si128(x, rk[0]);
        unsigned char out[16];
        _mm_storeu_si128((__m128i *)out, x);
        for (int i = 0; i < 16; i++) printf("%02x", out[i]);
        printf("\n");
        return 0;
    }

    if (argc < 3) {
        printf("usage: keybf <pid> <hex16 block>\n");
        return 1;
    }
    DWORD pid = (DWORD)strtoul(argv[1], NULL, 10);
    unsigned char blk[16];
    if (strlen(argv[2]) < 32 || !hex2bin(argv[2], blk, 16)) {
        printf("bad block\n");
        return 1;
    }
    __m128i cb = _mm_loadu_si128((const __m128i *)blk);

    HANDLE h = OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, FALSE, pid);
    if (!h) {
        printf("OpenProcess failed %lu\n", GetLastError());
        return 2;
    }

    // Pass 1: total readable committed bytes for accurate progress %
    MEMORY_BASIC_INFORMATION mbi;
    unsigned long long addr = 0x10000;
    unsigned long long total_bytes = 0;
    while (addr < 0x7FFFFFFFFFFFULL) {
        if (!VirtualQueryEx(h, (LPCVOID)addr, &mbi, sizeof(mbi))) break;
        SIZE_T rsize = mbi.RegionSize;
        if (rsize == 0) break;
        if (mbi.State == MEM_COMMIT && is_readable_protect(mbi.Protect)) {
            total_bytes += (unsigned long long)rsize;
        }
        addr += rsize;
    }

    unsigned char *buf = (unsigned char *)malloc(CHUNK);
    if (!buf) {
        CloseHandle(h);
        return 3;
    }

    int nthreads = omp_get_max_threads();
    printf("threads=%d\n", nthreads);
    printf("TOTAL %llu\n", total_bytes);
    fflush(stdout);

    addr = 0x10000;
    unsigned long long scanned = 0;
    unsigned long long last_report = 0;
    volatile int found = 0;

    while (addr < 0x7FFFFFFFFFFFULL && !found) {
        if (!VirtualQueryEx(h, (LPCVOID)addr, &mbi, sizeof(mbi))) break;
        SIZE_T rsize = mbi.RegionSize;
        if (rsize == 0) break;
        if (mbi.State == MEM_COMMIT && is_readable_protect(mbi.Protect)) {
            SIZE_T off = 0;
            while (off < rsize && !found) {
                SIZE_T n = (rsize - off > CHUNK) ? CHUNK : (rsize - off);
                SIZE_T got = read_chunk_resilient(h, addr + off, buf, n);
                if (got >= 32) {
                    long long limit = (long long)got - 32;
                    #pragma omp parallel for schedule(static)
                    for (long long i = 0; i <= limit; i += 4) {
                        if (found) continue;
                        __m128i rk[15];
                        expand256(buf + i, rk);
                        __m128i b = _mm_xor_si128(cb, rk[14]);
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[13]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[12]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[11]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[10]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[9]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[8]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[7]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[6]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[5]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[4]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[3]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[2]));
                        b = _mm_aesdec_si128(b, _mm_aesimc_si128(rk[1]));
                        b = _mm_aesdeclast_si128(b, rk[0]);
                        unsigned char out[16];
                        _mm_storeu_si128((__m128i *)out, b);
                        if (is_valid_mount_pt(out)) {
                            #pragma omp critical
                            {
                                if (!found) {
                                    printf("HIT addr=%llx key=", addr + off + i);
                                    for (int q = 0; q < 32; q++) printf("%02x", buf[i + q]);
                                    printf("\n");
                                    fflush(stdout);
                                    found = 1;
                                }
                            }
                        }
                    }
                }
                // Advance with 32-byte overlap at chunk boundary so keys straddling chunks are never missed
                SIZE_T step = (n == CHUNK && off + n < rsize) ? (n - 32) : n;
                scanned += step;
                off += step;

                if (scanned - last_report >= (32ULL << 20)) {
                    printf("PROGRESS %llu %llu\n", scanned, total_bytes);
                    fflush(stdout);
                    last_report = scanned;
                }
            }
        }
        addr += rsize;
    }

    if (found) {
        printf("PROGRESS %llu %llu\n", total_bytes, total_bytes);
        printf("scanned=%lluMB\n", scanned >> 20);
        fflush(stdout);
        free(buf);
        CloseHandle(h);
        return 0;
    }
    printf("not found, scanned=%lluMB\n", scanned >> 20);
    fflush(stdout);
    free(buf);
    CloseHandle(h);
    return 4;
}
