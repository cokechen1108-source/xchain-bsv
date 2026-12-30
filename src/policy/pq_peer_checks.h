#pragma once

#include <algorithm>
#include <chrono>
#include <map>
#include <mutex>
#include <string>

namespace pq {

// Only a synchronous P2P mempool request carries a meter. Nothing is stored
// in a CScriptCheck or copied to the block validation queues.
class PeerBuckets
{
    using Clock = std::chrono::steady_clock;
    struct Bucket
    {
        Clock::time_point last;
        double remaining;
    };
    std::mutex mutex;
    std::map<std::string, Bucket> sources;
    const unsigned rate;

public:
    static constexpr unsigned defaultRate = 512;
    static constexpr unsigned maxRate = 1000000;
    // Two flag sets can each require 128 cold checks on one normal spend.
    static constexpr unsigned burst = 256;

    explicit PeerBuckets(unsigned perSecond) : rate{perSecond} {}

    bool take(const std::string& ip)
    {
        std::lock_guard lock{mutex};
        const auto now = Clock::now();
        auto it = sources.find(ip);
        if (it == sources.end())
        {
            // Isolated PQ permits at most a /24 plus one disconnected-peer
            // bucket. Bound memory even if the address policy changes later.
            if (sources.size() >= 512)
            {
                std::erase_if(sources, [now](const auto& item) {
                    return now - item.second.last >= std::chrono::seconds{burst};
                });
                if (sources.size() >= 512)
                    return false;
            }
            it = sources.emplace(ip, Bucket{now, burst}).first;
        }
        auto& bucket = it->second;
        const std::chrono::duration<double> elapsed = now - bucket.last;
        bucket.last = now;
        bucket.remaining = std::min<double>(burst, bucket.remaining + elapsed.count() * rate);
        if (bucket.remaining < 1)
            return false;
        bucket.remaining -= 1;
        return true;
    }
};

struct PeerChecks
{
    PeerBuckets& buckets;
    const std::string ip;
    bool limited{false};
    static constexpr const char* reason = "pq-peer-rate";

    bool take()
    {
        if (!limited)
            limited = !buckets.take(ip);
        return !limited;
    }
};
} // namespace pq
