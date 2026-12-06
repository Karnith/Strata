// q4_pcache_test.cpp - Q4-PCACHE (story-engine fork): the PrefixCache of q4_ckpt.hpp on a host-only fake engine.  No GPU, no model:
//   g++ -std=c++17 -O1 -I. -I../../include -I<cuda>/include q4_pcache_test.cpp -o q4_pcache_test && ./q4_pcache_test
// The fake keeps one slot: a cell per position holding its token, and a "state" that is the position plus a checksum of the cells below it.  Its ckpt_restore
// refuses a state whose checksum does not match the cells, so every restore checks that the KV spans were put back first and put back right.
#include "q4_ckpt.hpp"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <numeric>

using strata::q4lite::PrefixCache;

namespace {

int g_fail = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); ++g_fail; } } while (0)

struct FakeEng {
    std::vector<int> cells = std::vector<int>(8192, -1);
    int p = 0;
    int fail_save_after = -1;   // kv_save calls left before one fails (-1: never)
    int restores = 0;

    int pos() const { return p; }
    void feed(const std::vector<int>& ids, int from, int to) { for (int i = from; i < to; ++i) cells[static_cast<size_t>(i)] = ids[static_cast<size_t>(i)]; p = to; }
    void scramble() { for (int& c : cells) c = -7; p = 0; }
    uint64_t sum(int n) const { uint64_t s = 1469598103934665603ull; for (int i = 0; i < n; ++i) s = (s ^ static_cast<uint32_t>(cells[static_cast<size_t>(i)])) * 1099511628211ull; return s; }

    size_t kv_span_bytes(int a, int b) const { return a % 4 == 0 && b > a ? static_cast<size_t>(b - a) * sizeof(int) : 0; }
    bool kv_save(int a, int b, uint8_t* out, size_t n, std::string& err) {
        if (fail_save_after == 0) { err = "injected"; return false; }
        if (fail_save_after > 0) --fail_save_after;
        if (n != kv_span_bytes(a, b) || b > p) { err = "bad span"; return false; }
        std::memcpy(out, &cells[static_cast<size_t>(a)], n);
        return true;
    }
    bool kv_restore(int a, int b, const uint8_t* in, size_t n, std::string& err) {
        if (n != kv_span_bytes(a, b)) { err = "bad span"; return false; }
        std::memcpy(&cells[static_cast<size_t>(a)], in, n);
        ++restores;
        return true;
    }
    size_t ckpt_bytes() const { return 16; }
    bool ckpt_save(std::vector<uint8_t>& out, std::string&) {
        out.resize(16);
        const int64_t pp = p;
        const uint64_t s = sum(p);
        std::memcpy(out.data(), &pp, 8);
        std::memcpy(out.data() + 8, &s, 8);
        return true;
    }
    bool ckpt_restore(const std::vector<uint8_t>& in, std::string& err) {
        int64_t pp; uint64_t s;
        std::memcpy(&pp, in.data(), 8);
        std::memcpy(&s, in.data() + 8, 8);
        if (sum(static_cast<int>(pp)) != s) { err = "the cells below the state do not hold its tokens"; return false; }
        p = static_cast<int>(pp);
        return true;
    }
};

std::vector<int> seq(int n, int seed) { std::vector<int> v(static_cast<size_t>(n)); for (int i = 0; i < n; ++i) v[static_cast<size_t>(i)] = seed * 100000 + i; return v; }
std::vector<int> join(std::vector<int> a, const std::vector<int>& b) { a.insert(a.end(), b.begin(), b.end()); return a; }

// a prompt read to `at` in the fake slot and saved there
bool read_and_save(PrefixCache& pc, FakeEng& e, const std::vector<int>& ids, int at, uint64_t tick) { e.feed(ids, 0, at); return pc.save(e, ids, tick, 0); }

}  // namespace

int main() {
    const size_t B = PrefixCache::kBlock * sizeof(int), state = 16;
    auto own = [&](int pos, int tail) { return state + static_cast<size_t>(tail) * sizeof(int) + static_cast<size_t>(pos) * sizeof(int) + static_cast<size_t>(pos / PrefixCache::kBlock) * 8; };

    {   // one entry: 2 blocks and a tail; restored into a scrambled slot, then found for a longer prompt and not for a different one
        PrefixCache pc; pc.set_budget_mib(64);
        FakeEng e;
        const std::vector<int> a = seq(900, 1);
        CHECK(read_and_save(pc, e, a, 600, 1));
        CHECK(pc.count() == 1);
        CHECK(pc.bytes() == 2 * B + own(600, 88));
        e.scramble();
        const int i = pc.best(a, 899);
        CHECK(i == 0 && pc.pos_of(i) == 600);
        int copied = 0; std::string err;
        CHECK(pc.restore(e, i, 0, 2, copied, err));
        CHECK(copied == 600 && e.pos() == 600);
        CHECK(pc.best(a, 599) < 0);                       // above the limit (the prompt's last token is never resumed)
        CHECK(pc.best(seq(900, 2), 899) < 0);             // another prompt
        std::vector<int> c = a; c[599] = -1;
        CHECK(pc.best(c, 899) < 0);                       // differs at the entry's last token
        c = a; c[600] = -1;
        CHECK(pc.best(c, 899) == 0);                      // differs only after it
        CHECK(read_and_save(pc, e, a, 600, 3) && pc.count() == 1);   // the same entry again: touched, not doubled
    }
    {   // two prompts that share their first block share it in memory; cells the slot already holds are not copied
        PrefixCache pc; pc.set_budget_mib(64);
        FakeEng e;
        const std::vector<int> brief = seq(300, 3);
        const std::vector<int> a = join(brief, seq(500, 4)), b = join(brief, seq(500, 5));
        CHECK(read_and_save(pc, e, a, 700, 1));           // blocks 0 (brief), 1 (a) + tail
        CHECK(read_and_save(pc, e, b, 700, 2));           // block 0 shared, block 1 (b) + tail
        CHECK(pc.count() == 2);
        CHECK(pc.bytes() == 3 * B + 2 * own(700, 188));
        // the slot holds b now; a resumes a's entry: block 0 (shared with b, already in the cells) is not copied
        const int ia = pc.best(a, 799);
        CHECK(ia >= 0 && pc.pos_of(ia) == 700);
        int copied = 0; std::string err;
        e.restores = 0;
        CHECK(pc.restore(e, ia, 300, 3, copied, err));    // 300: the tokens the slot shares with a
        CHECK(copied == 700 - 256 && e.restores == 2);    // block 1 and the tail
    }
    {   // the budget: the least recently used entry goes, a block goes with its last entry, and nothing is left behind
        const int mib = 1;
        PrefixCache pc; pc.set_budget_mib(mib);
        FakeEng e;
        std::vector<std::vector<int>> p;
        for (int k = 0; k < 12; ++k) p.push_back(seq(25600 + 4, 10 + k));
        e.cells.assign(30000, -1);
        // an entry at 25600: 100 blocks (100 KiB in the fake) + its own 100 KiB of tokens (in the real engine a block is 5.6 MiB, the tokens 1 KiB): 5 fit in 1 MiB
        for (int k = 0; k < 12; ++k) CHECK(read_and_save(pc, e, p[static_cast<size_t>(k)], 25600, static_cast<uint64_t>(k + 1)));
        CHECK(pc.bytes() == 5 * (100 * B + own(25600, 0)));
        CHECK(pc.count() == 5);
        CHECK(pc.best(p[6], 25603) < 0 && pc.best(p[7], 25603) >= 0 && pc.best(p[11], 25603) >= 0);
        // touch the oldest kept one, add another: the next oldest goes instead
        int copied = 0; std::string err;
        CHECK(pc.restore(e, pc.best(p[7], 25603), 0, 100, copied, err));
        CHECK(read_and_save(pc, e, seq(25604, 99), 25600, 101));
        CHECK(pc.best(p[7], 25603) >= 0 && pc.best(p[8], 25603) < 0);
        // an entry larger than the whole budget is refused without dropping the others
        const size_t before = pc.count();
        e.cells.assign(300000, -1);
        CHECK(!read_and_save(pc, e, seq(270000, 98), 269000, 102));
        CHECK(pc.count() == before);
    }
    {   // a save that fails half way gives back what it took
        PrefixCache pc; pc.set_budget_mib(64);
        FakeEng e;
        const std::vector<int> a = seq(1100, 7), b = join(std::vector<int>(a.begin(), a.begin() + 512), seq(600, 8));
        CHECK(read_and_save(pc, e, a, 1024, 1));          // 4 blocks
        const size_t bytes = pc.bytes();
        e.fail_save_after = 1;                            // b shares 2 blocks; its first new block saves, the second fails
        CHECK(!read_and_save(pc, e, b, 1100, 2));
        e.fail_save_after = -1;
        CHECK(pc.count() == 1 && pc.bytes() == bytes);
        e.scramble();
        int copied = 0; std::string err;
        CHECK(pc.restore(e, pc.best(a, 1099), 0, 3, copied, err));   // a's shared blocks are intact
        CHECK(read_and_save(pc, e, b, 1100, 4) && pc.count() == 2);
        CHECK(pc.bytes() == bytes + 2 * B + own(1100, 76));
    }
    {   // what the budget costs: drops counted, a lookup a dropped entry would have taken further is lost (and by how many tokens), nothing else is
        PrefixCache pc; pc.set_budget_mib(1);
        double now = 1000.0;
        pc.set_clock([&] { return now; });
        FakeEng e;
        e.cells.assign(30000, -1);
        std::vector<std::vector<int>> p;
        for (int k = 0; k < 8; ++k) p.push_back(seq(25600 + 4, 40 + k));
        for (int k = 0; k < 8; ++k) CHECK(read_and_save(pc, e, p[static_cast<size_t>(k)], 25600, static_cast<uint64_t>(k + 1)));   // 5 fit (as above): 3 dropped
        CHECK(pc.total().saved == 8 && pc.total().dropped == 3 && pc.count() == 5);
        CHECK(pc.total().dropped_bytes == 3 * (100 * B + own(25600, 0)));
        // p[0] was dropped: a lookup for it finds nothing and is lost, 25600 tokens read again
        CHECK(pc.best(p[0], 25603) < 0);
        CHECK(pc.note_lookup(p[0], 25603, 0) == 25600);
        CHECK(pc.total().lookups == 1 && pc.total().lost == 1 && pc.total().lost_tokens == 25600 && pc.total().resumed == 0);
        // p[7] is kept: found, not lost
        CHECK(pc.note_lookup(p[7], 25603, 25600) == 0 && pc.total().resumed == 1 && pc.total().lost == 1);
        // a prompt that differs from the dropped one at its last token, or a limit below the dropped entry: not lost
        std::vector<int> c = p[1]; c[25599] = -1;
        CHECK(pc.note_lookup(c, 25603, 0) == 0);
        CHECK(pc.note_lookup(p[1], 25599, 0) == 0);
        // a prompt that starts with the dropped one and goes on: lost; one that found a shorter entry: lost the difference
        CHECK(pc.note_lookup(join(p[2], seq(300, 90)), 25903, 0) == 25600);
        CHECK(pc.note_lookup(p[2], 25603, 512) == 25600 && pc.total().lost_tokens == 25600 + 25600 + 25088);
        // a dropped entry saved again is found, not lost
        CHECK(read_and_save(pc, e, p[0], 25600, 20));
        CHECK(pc.best(p[0], 25603) >= 0 && pc.note_lookup(p[0], 25603, 25600) == 0);
        CHECK(pc.total().dropped == 4 && pc.total().saved == 9);
        // the summary: nothing until the window has run a minute, then one line at the next event, and a new window
        CHECK(pc.due_line(now + 30).empty());
        CHECK(pc.window().lookups == 7);
        const std::string line = pc.due_line(now + 61);
        CHECK(line.find("q4-lite: prefix cache ") == 0);
        CHECK(line.find(": 7 lookups (3 resumed, 3 lost to a drop: 76288 tokens read again), 9 saved, 4 dropped (") != std::string::npos);
        CHECK(line.find("; 5 entries, ") != std::string::npos && line.find("since start: 7 lookups (3 resumed, 3 lost: 76288 tokens), 9 saved, 4 dropped (") != std::string::npos);
        CHECK(!pc.window().any() && pc.total().lookups == 7);
        CHECK(pc.due_line(now + 200).empty());            // an empty window says nothing
        now += 300;                                       // the next event opens the next window; its line waits for its own minute
        CHECK(pc.note_lookup(p[7], 25603, 25600) == 0 && pc.window().lookups == 1);
        CHECK(pc.due_line(now + 59).empty() && !pc.due_line(now + 60).empty());
    }
    {   // the ring of dropped entries keeps the last kGhosts: an older drop is no longer told apart (it counts as a lookup that found nothing)
        PrefixCache pc; pc.set_budget_mib(1);
        pc.set_clock([] { return 0.0; });
        FakeEng e;
        e.cells.assign(30000, -1);
        const int kept = 5, n = static_cast<int>(PrefixCache::kGhosts) + kept + 1;   // kGhosts + 1 drops: the first is pushed out of the ring by the last
        for (int k = 0; k < n; ++k) CHECK(read_and_save(pc, e, seq(25604, 5000 + k), 25600, static_cast<uint64_t>(k + 1)));
        CHECK(pc.total().dropped == static_cast<uint64_t>(n - kept));
        CHECK(pc.note_lookup(seq(25604, 5000), 25603, 0) == 0);        // the first drop: out of the ring
        CHECK(pc.note_lookup(seq(25604, 5001), 25603, 0) == 25600);    // the second: still in it
    }
    std::printf(g_fail ? "%d check(s) failed\n" : "q4_pcache_test: all checks passed\n", g_fail);
    return g_fail ? 1 : 0;
}
