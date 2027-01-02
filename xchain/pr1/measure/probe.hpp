// Used only in a scratch copy of pq_signature.cpp. No key or message data logged.
#include <sys/resource.h>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <openssl/evp.h>

namespace pr1 {
using Clock = std::chrono::steady_clock;
struct Probe;
inline thread_local Probe* current = nullptr;
struct Probe {
    size_t keys;
    unsigned calls{};
    int64_t ns[2]{};
    explicit Probe(size_t k) : keys(k) { current = this; }
    ~Probe() {
        current = nullptr;
        struct rusage r{};
        if (getrusage(RUSAGE_SELF, &r) != 0) return;
        const auto now = std::chrono::duration_cast<std::chrono::nanoseconds>(
            Clock::now().time_since_epoch()).count();
        const auto cpu = (r.ru_utime.tv_sec + r.ru_stime.tv_sec) * 1000000LL +
                         r.ru_utime.tv_usec + r.ru_stime.tv_usec;
#ifdef __APPLE__
        const auto rss = r.ru_maxrss;
#else
        const auto rss = r.ru_maxrss * 1024;
#endif
        std::fprintf(stderr, "PQ %zu %u %lld %lld %lld %lld %lld\n",
                     keys, calls, (long long)ns[0], (long long)ns[1],
                     (long long)now, (long long)cpu, (long long)rss);
    }
};

inline int measure(EVP_MD_CTX* ctx, const unsigned char* sig, size_t siglen,
                   const unsigned char* msg, size_t msglen) {
    const auto start = Clock::now();
    const int result = EVP_DigestVerify(ctx, sig, siglen, msg, msglen);
    const auto end = Clock::now();
    if (current && current->calls < 2)
        current->ns[current->calls++] =
            std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count();
    return result;
}
} // namespace pr1
