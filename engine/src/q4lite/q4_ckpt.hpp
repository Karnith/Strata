// src/q4lite/q4_ckpt.hpp - Q4-CKPT (story-engine fork, docs/STORY_ENGINE_PLAN.md phase 4): per-slot checkpoints of the Qwen4 engine's state inside a prompt.
//
// Without them a slot reuses its cache only when the next prompt extends what it holds (the prompt and its answer): Qwen4's recurrent layers cannot rewind.  A
// checkpoint is a copy of the slot's carried state at a position P (Q4Engine::ckpt_save: about 63 MiB on Qwen4-35B-A3B, in host memory); the KV cells below P
// are left in place.  A later request in that slot whose prompt agrees with the slot up to P starts there (RESUME P) instead of from 0.
//
// Where (marks, positions in the prompt): the last turn token (<|im_start|>), where the history ends and the new turn begins, which the next request of the same
// chat renders again; the turn token before it, where the last message begins, for a request that keeps the history (the context) and asks something new in
// that message (on Qwen4 a "first turn" mark would be useless: the effort turn comes first, a few tokens in); and pin=N (strata_prefix).  ckpt=0
// (strata_checkpoint: false) skips the two turn marks.  A save is made at the end of the prompt chunk that reaches the mark or the last chunk end before it, never
// by splitting a chunk: a prompt read cold is read in exactly the chunks it was read in before, and one read from a checkpoint continues on the same grid.
//
// Valid while the KV cells below P still hold its tokens: every time a slot is fed from a position r, its checkpoints above r are dropped (keep_upto).  Off by
// default (--slot-ckpt 0 / STRATA_Q4_SLOT_CKPT unset): nothing here runs and the engine answers byte for byte as before.
//
// Q4-PCACHE (the same fork, problem 4 of the plan): checkpoints any slot can resume.  A slot checkpoint needs its slot's own KV cells, so a slot that reads
// another prompt from below P loses it; with many kinds of call over a few slots (storyai's) that is most of them.  An entry of the PrefixCache holds the carried
// state at P (ckpt_save) AND the attention cells below P (Q4Engine::kv_save: about 21 KiB a token on Qwen4-35B-A3B at fp16), so whichever slot reads a prompt
// that starts with the entry's tokens restores it.  The cells are kept in blocks of kBlock tokens keyed by a hash of every token up to the block's end and are
// shared by the entries: prompts that start alike (a story's brief) hold those blocks once.  An entry is found by comparing its tokens exactly, never by the hash
// alone.  A budget in MiB of host memory (--prefix-cache / STRATA_Q4_PREFIX_CACHE_MIB, 0 = off) drops the least recently used entry; a block goes with its last
// entry.  With the cache on the slots keep no checkpoints of their own (their saves become entries) and two more marks are taken: the first two turn tokens at
// least kBlock tokens in (the end of a brief that several kinds of call share).  The cells come from whichever read made them first, so a resumed prompt is the
// same prompt read on that read's chunk grid: equal in value to a cold read, not always equal in every bit.
//
// What the budget costs (the same fork, storyaiapp's Q4J / Q4K): the cache counts the entries it drops and remembers the last kGhosts of them as a position and a
// hash of their tokens (never the tokens).  A lookup that a dropped entry would have taken further than what it found is "lost to a drop", and the tokens
// between are read again.  The lines say so (counts only): the save line gets "dropped N (X MiB)", the lookup line "a dropped entry started it to P", and once a
// minute, when anything happened, one line sums up the minute and the run so far ("q4-lite: prefix cache 23:41:07-23:42:05: ...").  Nothing here changes
// which entry is kept, found or dropped.
#pragma once

#include "q4_engine.hpp"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <functional>
#include <string>
#include <unordered_map>
#include <vector>

namespace strata::q4lite {

struct CkptMarks {
    int m[5] = {-1, -1, -1, -1, -1};   // the last turn token, the turn token before it, the pin; Q4-PCACHE: the first two turn tokens at least 256 in
};

// the marks of a prompt (positions 1 .. T0-1; -1 = none).  front (Q4-PCACHE): also the first two turn tokens at position 256 or later
inline CkptMarks ckpt_marks(const std::vector<int>& ids, int turn_tok, int pin, bool turns, bool front = false) {
    CkptMarks k;
    const int T0 = static_cast<int>(ids.size());
    if (turns && turn_tok >= 0) {
        int n = 0;
        for (int i = T0 - 1; i >= 1 && n < 2; --i)
            if (ids[static_cast<size_t>(i)] == turn_tok) k.m[n++] = i;
        n = 0;
        for (int i = 256; front && i < T0 && n < 2; ++i)
            if (ids[static_cast<size_t>(i)] == turn_tok) k.m[3 + n++] = i;
    }
    if (pin >= 1 && pin < T0) k.m[2] = pin;
    return k;
}

// ---- Q4-PCACHE: checkpoints with their KV cells, shared by every slot (see the top of this file)
class PrefixCache {
public:
    static constexpr int kBlock = 256;

    static constexpr size_t kGhosts = 4096;   // dropped entries remembered (16 bytes each) to tell a lookup lost to a drop
    static constexpr double kReportS = 60.0;  // the summary line: once a window has run this long (seconds), at the next event

    void set_budget_mib(int mib) { budget_ = static_cast<size_t>(std::max(0, mib)) << 20; }
    bool on() const { return budget_ > 0; }
    size_t bytes() const { return bytes_; }
    size_t count() const { return list_.size(); }
    int pos_of(int i) const { return list_[static_cast<size_t>(i)].pos; }

    // ---- what the budget costs (see the top of this file).  Counts only.
    struct Tally {
        uint64_t lookups = 0, resumed = 0, lost = 0, lost_tokens = 0;   // lost: lookups a dropped entry would have taken further; lost_tokens: the tokens read again
        uint64_t saved = 0, refused = 0, dropped = 0, dropped_bytes = 0;  // refused: an entry larger than the whole budget
        bool any() const { return lookups || saved || refused || dropped; }
    };
    const Tally& total() const { return total_; }
    const Tally& window() const { return win_; }
    // the clock of the summary line (seconds, steady); a test sets its own.  The line's times of day come from the wall clock.
    void set_clock(std::function<double()> f) { clock_ = std::move(f); }

    // a lookup of `ids` (the resume limit `limit`) found an entry at `got` (0: none).  Returns where a dropped entry would have started it (> got), or 0
    int note_lookup(const std::vector<int>& ids, int limit, int got) {
        event();
        ++win_.lookups; ++total_.lookups;
        if (got > 0) { ++win_.resumed; ++total_.resumed; }
        const int top = std::min(limit, static_cast<int>(ids.size()));
        int need = 0;
        for (const Ghost& g : ghosts_) if (g.pos > got && g.pos <= top) need = std::max(need, g.pos);
        if (need == 0) return 0;
        pre_.resize(static_cast<size_t>(need) + 1);
        uint64_t h = kSeed;
        pre_[0] = h;
        for (int t = 0; t < need; ++t) pre_[static_cast<size_t>(t) + 1] = h = mix(h, ids[static_cast<size_t>(t)]);
        int best = got;
        for (const Ghost& g : ghosts_) if (g.pos > best && g.pos <= need && pre_[static_cast<size_t>(g.pos)] == g.hash) best = g.pos;
        if (best <= got) return 0;
        ++win_.lost; ++total_.lost;
        win_.lost_tokens += static_cast<uint64_t>(best - got); total_.lost_tokens += static_cast<uint64_t>(best - got);
        return best;
    }

    // the summary of the window if it has run kReportS seconds by `now` and anything happened in it ("" otherwise); a line returned starts a new window
    std::string due_line(double now) {
        if (!win_.any() || now - win_t0_ < kReportS) return {};
        char a[16], b[16], line[640];
        stamp(win_w0_, a); stamp(win_w1_, b);
        const Tally& w = win_; const Tally& t = total_;
        std::snprintf(line, sizeof line, "q4-lite: prefix cache %s-%s: %llu lookups (%llu resumed, %llu lost to a drop: %llu tokens read again), %llu saved, %llu dropped (%.0f MiB), "
                      "%llu refused; %zu entries, %.0f of %.0f MiB; since start: %llu lookups (%llu resumed, %llu lost: %llu tokens), %llu saved, %llu dropped (%.0f MiB), %llu refused",
                      a, b, ull(w.lookups), ull(w.resumed), ull(w.lost), ull(w.lost_tokens), ull(w.saved), ull(w.dropped), w.dropped_bytes / 1048576.0, ull(w.refused),
                      list_.size(), bytes_ / 1048576.0, budget_ / 1048576.0,
                      ull(t.lookups), ull(t.resumed), ull(t.lost), ull(t.lost_tokens), ull(t.saved), ull(t.dropped), t.dropped_bytes / 1048576.0, ull(t.refused));
        win_ = Tally{};
        return line;
    }

    // the entry to resume `ids` from: the longest whose tokens are ids[0 .. pos) with pos <= limit (-1: none)
    int best(const std::vector<int>& ids, int limit) const {
        int b = -1;
        for (size_t i = 0; i < list_.size(); ++i) {
            const Entry& e = list_[i];
            if (e.pos > limit || e.pos > static_cast<int>(ids.size()) || (b >= 0 && e.pos <= list_[static_cast<size_t>(b)].pos)) continue;
            if (std::equal(e.tok.begin(), e.tok.end(), ids.begin())) b = static_cast<int>(i);
        }
        return b;
    }

    // entry i into the engine's CURRENT slot; its cells [0, valid) already hold the entry's tokens (the blocks wholly below are not copied again).  copied: the
    // tokens whose cells were copied.  A failure leaves the slot unusable: the caller resets it.
    template <class Eng>   // Q4Engine (a template so that q4_pcache_test.cpp can run it on a host-only fake)
    bool restore(Eng& eng, int i, int valid, uint64_t tick, int& copied, std::string& err) {
        Entry& e = list_[static_cast<size_t>(i)];
        const int n = e.pos / kBlock;
        copied = 0;
        for (int b = 0; b < n; ++b) {
            if ((b + 1) * kBlock <= valid) continue;
            auto it = blocks_.find(e.keys[static_cast<size_t>(b)]);
            if (it == blocks_.end()) { err = "a block of the entry is missing"; return false; }
            if (!eng.kv_restore(b * kBlock, (b + 1) * kBlock, it->second.buf.data(), it->second.buf.size(), err)) return false;
            copied += kBlock;
        }
        if (e.pos > n * kBlock) {
            if (!eng.kv_restore(n * kBlock, e.pos, e.tail.data(), e.tail.size(), err)) return false;
            copied += e.pos - n * kBlock;
        }
        if (!eng.ckpt_restore(e.state, err)) return false;
        e.used = tick;
        return true;
    }

    // the engine's current slot at pos() as the entry of ids[0 .. pos()) (`ids`: the prompt the slot is reading).  A failed save is only a missed optimisation.
    template <class Eng>
    bool save(Eng& eng, const std::vector<int>& ids, uint64_t tick, int slot) {
        const int pos = eng.pos();
        if (pos < 1 || pos > static_cast<int>(ids.size())) return false;
        for (Entry& e : list_)
            if (e.pos == pos && std::equal(e.tok.begin(), e.tok.end(), ids.begin())) { e.used = tick; return true; }
        const int n = pos / kBlock;
        std::vector<uint64_t> keys(static_cast<size_t>(n));
        uint64_t h = kSeed;
        for (int b = 0; b < n; ++b) {
            for (int t = b * kBlock; t < (b + 1) * kBlock; ++t) h = mix(h, ids[static_cast<size_t>(t)]);
            keys[static_cast<size_t>(b)] = h;
        }
        const size_t blk = eng.kv_span_bytes(0, kBlock), tail_n = pos > n * kBlock ? eng.kv_span_bytes(n * kBlock, pos) : 0, state_n = eng.ckpt_bytes();
        if (!blk || !state_n || (pos > n * kBlock && !tail_n)) return false;
        int fresh = 0;
        for (uint64_t k : keys) {
            auto it = blocks_.find(k);
            if (it == blocks_.end()) ++fresh;
            else ++it->second.refs;   // held while older entries make room
        }
        const size_t own = state_n + tail_n + static_cast<size_t>(pos) * sizeof(int) + keys.size() * sizeof(uint64_t);
        const size_t need = own + static_cast<size_t>(fresh) * blk, held = static_cast<size_t>(n - fresh) * blk;
        event();
        const uint64_t drops0 = total_.dropped, dbytes0 = total_.dropped_bytes;
        if (need + held <= budget_)
            while (bytes_ + need > budget_ && !list_.empty()) drop(lru());
        if (bytes_ + need > budget_) {
            release(keys);
            ++win_.refused; ++total_.refused;
            std::fprintf(stderr, "q4-lite: slot %d: no cache entry at %d (%.0f MiB needed, the budget is %.0f MiB)\n", slot, pos, (need + held) / 1048576.0, budget_ / 1048576.0);
            return false;
        }
        char dropped[64] = "";
        if (total_.dropped > drops0)
            std::snprintf(dropped, sizeof dropped, "; dropped %llu (%.0f MiB)", ull(total_.dropped - drops0), (total_.dropped_bytes - dbytes0) / 1048576.0);
        std::string err;
        bool ok = true;
        for (int b = 0; ok && b < n; ++b) {
            const uint64_t k = keys[static_cast<size_t>(b)];
            if (blocks_.count(k)) continue;
            Block nb;
            nb.buf.resize(blk);
            if (!(ok = eng.kv_save(b * kBlock, (b + 1) * kBlock, nb.buf.data(), blk, err))) break;
            nb.refs = 1;
            blocks_.emplace(k, std::move(nb));
            bytes_ += blk;
        }
        Entry e;
        if (ok && tail_n) {
            e.tail.resize(tail_n);
            ok = eng.kv_save(n * kBlock, pos, e.tail.data(), tail_n, err);
        }
        if (ok) ok = eng.ckpt_save(e.state, err);
        if (!ok) {
            release(keys);   // the blocks it held and the ones it made (a key not made is not in the map)
            std::fprintf(stderr, "q4-lite: slot %d: no cache entry at %d (%s)\n", slot, pos, err.c_str());
            return false;
        }
        e.pos = pos;
        e.used = tick;
        e.tok.assign(ids.begin(), ids.begin() + pos);
        e.keys = std::move(keys);
        e.own = own;
        bytes_ += own;
        list_.push_back(std::move(e));
        ++win_.saved; ++total_.saved;
        std::fprintf(stderr, "q4-lite: slot %d: cache entry at %d (%d new blocks; %zu entries, %.0f of %.0f MiB%s)\n", slot, pos, fresh, list_.size(), bytes_ / 1048576.0, budget_ / 1048576.0, dropped);
        return true;
    }

private:
    struct Block { std::vector<uint8_t> buf; int refs = 0; };
    struct Entry { int pos = 0; uint64_t used = 0; size_t own = 0; std::vector<int> tok; std::vector<uint64_t> keys; std::vector<uint8_t> tail, state; };
    struct Ghost { int pos = 0; uint64_t hash = 0; };   // a dropped entry: its position and the running hash of its tokens

    static constexpr uint64_t kSeed = 0x243F6A8885A308D3ull;   // the running hash's start (the block keys use it too)
    static unsigned long long ull(uint64_t v) { return static_cast<unsigned long long>(v); }
    static void stamp(std::time_t t, char out[16]) {
        std::tm tm{};
        localtime_r(&t, &tm);
        std::strftime(out, 16, "%H:%M:%S", &tm);
    }
    // an event of the cache: the window that has run its time is printed first; the event then opens a window or extends it
    void event() {
        const double now = clock_ ? clock_() : std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
        const std::string line = due_line(now);
        if (!line.empty()) std::fprintf(stderr, "%s\n", line.c_str());
        const std::time_t wall = std::time(nullptr);
        if (!win_.any()) { win_t0_ = now; win_w0_ = wall; }
        win_w1_ = wall;
    }

    static uint64_t mix(uint64_t h, int t) {   // splitmix64 of the running hash and the token
        uint64_t z = h ^ (static_cast<uint64_t>(static_cast<uint32_t>(t)) + 0x9E3779B97F4A7C15ull);
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
        return z ^ (z >> 31);
    }
    size_t lru() const {
        size_t b = 0;
        for (size_t i = 1; i < list_.size(); ++i) if (list_[i].used < list_[b].used) b = i;
        return b;
    }
    // one reference less on every block of `keys` that is in the map; a block nobody holds goes
    void release(const std::vector<uint64_t>& keys) {
        for (uint64_t k : keys) {
            auto it = blocks_.find(k);
            if (it != blocks_.end() && --it->second.refs <= 0) { bytes_ -= it->second.buf.size(); blocks_.erase(it); }
        }
    }
    void drop(size_t i) {
        Entry& e = list_[i];
        uint64_t h = kSeed;
        for (int t : e.tok) h = mix(h, t);
        const Ghost g{e.pos, h};
        if (ghosts_.size() < kGhosts) ghosts_.push_back(g);
        else ghosts_[ghost_next_] = g;
        ghost_next_ = (ghost_next_ + 1) % kGhosts;
        const size_t before = bytes_;
        release(e.keys);
        bytes_ -= e.own;
        ++win_.dropped; ++total_.dropped;
        win_.dropped_bytes += before - bytes_; total_.dropped_bytes += before - bytes_;
        list_.erase(list_.begin() + static_cast<long>(i));
    }

    size_t budget_ = 0, bytes_ = 0;
    std::vector<Entry> list_;
    std::unordered_map<uint64_t, Block> blocks_;
    std::vector<Ghost> ghosts_;   // the last kGhosts dropped entries (a ring)
    size_t ghost_next_ = 0;
    std::vector<uint64_t> pre_;   // note_lookup's running hashes of the prompt (kept to spare an allocation per lookup)
    Tally win_, total_;
    double win_t0_ = 0;
    std::time_t win_w0_ = 0, win_w1_ = 0;
    std::function<double()> clock_;
};

// a chunk of the prompt read ended at `end`, the next one (if any) holds `next` tokens: true when a mark lies in [end, end + next) or at `end` itself
inline bool ckpt_due(const CkptMarks& k, int start, int end, int next) {
    if (end <= start) return false;
    for (int m : k.m)
        if (m >= end && (m == end || m < end + next)) return true;
    return false;
}

class SlotCkpts {
public:
    struct C { int pos = 0; uint64_t used = 0; std::vector<uint8_t> buf; };

    void set_cap(int cap) { cap_ = std::max(0, cap); }
    // Q4-PCACHE: with a cache that is on, this slot's saves become entries of that cache (`tok`: the slot's tokens, the prompt it reads) and its own list stays empty
    void bind(PrefixCache* pc, const std::vector<int>* tok) {
        pc_ = pc && pc->on() && tok ? pc : nullptr;
        tok_ = tok;
        if (pc_) cap_ = 0;
    }
    PrefixCache* shared() const { return pc_; }
    bool on() const { return cap_ > 0 || pc_ != nullptr; }
    // the checkpoint to resume from: the largest position <= limit (-1: none)
    int best(int limit) const {
        int b = -1;
        for (size_t i = 0; i < list_.size(); ++i)
            if (list_[i].pos <= limit && (b < 0 || list_[i].pos > list_[static_cast<size_t>(b)].pos)) b = static_cast<int>(i);
        return b;
    }
    const C& at(int i) const { return list_[static_cast<size_t>(i)]; }
    size_t count() const { return list_.size(); }
    void touch(int i, uint64_t tick) { list_[static_cast<size_t>(i)].used = tick; }
    // the slot is fed from `pos`: the cells above it change, so do the checkpoints there
    void keep_upto(int pos) {
        for (size_t i = 0; i < list_.size();)
            if (list_[i].pos > pos) { spare_.push_back(std::move(list_[i].buf)); list_.erase(list_.begin() + static_cast<long>(i)); }
            else ++i;
        if (spare_.size() > 1) spare_.resize(1);
    }
    void clear() { keep_upto(0); }
    bool has(int pos) const {
        for (const C& c : list_) if (c.pos == pos) return true;
        return false;
    }
    // save the engine's current slot (at E.pos()); the least recently used checkpoint makes room.  A failed save is only a missed optimisation.
    bool save(Q4Engine& E, uint64_t tick, int slot) {
        if (pc_) return pc_->save(E, *tok_, tick, slot);
        const int pos = E.pos();
        for (C& c : list_) if (c.pos == pos) { c.used = tick; return true; }
        std::vector<uint8_t> buf;
        if (static_cast<int>(list_.size()) >= cap_) {
            auto lru = std::min_element(list_.begin(), list_.end(), [](const C& a, const C& b) { return a.used < b.used; });
            buf = std::move(lru->buf);
            list_.erase(lru);
        } else if (!spare_.empty()) {
            buf = std::move(spare_.back());
            spare_.pop_back();
        }
        std::string err;
        if (!E.ckpt_save(buf, err)) {
            std::fprintf(stderr, "q4-lite: slot %d: no checkpoint at %d (%s)\n", slot, pos, err.c_str());
            return false;
        }
        list_.push_back(C{pos, tick, std::move(buf)});
        std::fprintf(stderr, "q4-lite: slot %d: checkpoint at %d (%zu kept)\n", slot, pos, list_.size());
        return true;
    }

private:
    int cap_ = 0;
    PrefixCache* pc_ = nullptr;
    const std::vector<int>* tok_ = nullptr;
    std::vector<C> list_;
    std::vector<std::vector<uint8_t>> spare_;   // one dropped checkpoint's memory, for the next save
};

// the start of a slot's next request: `start` from the extension rule (the slot's held tokens are a prefix of the prompt); 0 there = look for a checkpoint
// at or below `common` (the tokens the prompt shares with the slot) and below T0.  Restores it into the engine's CURRENT slot and returns its position (0: none).
// Q4-PCACHE: with a shared cache, the longest entry that starts `ids` (the new prompt); `fed` is how many of the slot's tokens its cells hold (with `common`,
// the cells that need no copy).  A failed restore returns 0 and the caller resets the slot.
inline int ckpt_resume(Q4Engine& E, SlotCkpts& ck, int slot, int common, int T0, uint64_t tick, const std::vector<int>& ids, int fed) {
    if (!ck.on()) return 0;
    if (PrefixCache* pc = ck.shared()) {
        const int i = pc->best(ids, T0 - 1);
        const int ghost = pc->note_lookup(ids, T0 - 1, i < 0 ? 0 : pc->pos_of(i));   // a dropped entry that started this prompt further (0: none)
        char lost[96] = "";
        if (ghost > 0) std::snprintf(lost, sizeof lost, "; a dropped entry started it to %d", ghost);
        if (i < 0) {
            if (pc->count() || ghost > 0) std::fprintf(stderr, "q4-lite: slot %d: no cache entry starts this prompt (%zu entries%s)\n", slot, pc->count(), lost);
            return 0;
        }
        const int valid = std::max(0, std::min({common, fed, E.pos()}));
        int copied = 0;
        std::string err;
        if (!pc->restore(E, i, valid, tick, copied, err)) {
            std::fprintf(stderr, "q4-lite: slot %d: cache entry at %d not restored (%s)\n", slot, pc->pos_of(i), err.c_str());
            return 0;
        }
        std::fprintf(stderr, "q4-lite: slot %d: resumed from the cache entry at %d (%d tokens shared with the slot, %d copied%s)\n", slot, pc->pos_of(i), common, copied, lost);
        return pc->pos_of(i);
    }
    const int i = ck.best(std::min(common, T0 - 1));
    if (i < 0) {
        if (ck.count()) std::fprintf(stderr, "q4-lite: slot %d: no checkpoint at or below %d of the %d shared tokens\n", slot, std::min(common, T0 - 1), common);
        return 0;
    }
    std::string err;
    if (!E.ckpt_restore(ck.at(i).buf, err)) {
        std::fprintf(stderr, "q4-lite: slot %d: checkpoint at %d not restored (%s)\n", slot, ck.at(i).pos, err.c_str());
        return 0;
    }
    ck.touch(i, tick);
    std::fprintf(stderr, "q4-lite: slot %d: resumed from the checkpoint at %d (%d tokens shared)\n", slot, ck.at(i).pos, common);
    return ck.at(i).pos;
}

}  // namespace strata::q4lite
