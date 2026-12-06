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
#pragma once

#include "q4_engine.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace strata::q4lite {

struct CkptMarks {
    int m[3] = {-1, -1, -1};   // the last turn token, the turn token before it, the pin
};

// the marks of a prompt (positions 1 .. T0-1; -1 = none)
inline CkptMarks ckpt_marks(const std::vector<int>& ids, int turn_tok, int pin, bool turns) {
    CkptMarks k;
    const int T0 = static_cast<int>(ids.size());
    if (turns && turn_tok >= 0) {
        int n = 0;
        for (int i = T0 - 1; i >= 1 && n < 2; --i)
            if (ids[static_cast<size_t>(i)] == turn_tok) k.m[n++] = i;
    }
    if (pin >= 1 && pin < T0) k.m[2] = pin;
    return k;
}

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
    bool on() const { return cap_ > 0; }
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
    std::vector<C> list_;
    std::vector<std::vector<uint8_t>> spare_;   // one dropped checkpoint's memory, for the next save
};

// the start of a slot's next request: `start` from the extension rule (the slot's held tokens are a prefix of the prompt); 0 there = look for a checkpoint
// at or below `common` (the tokens the prompt shares with the slot) and below T0.  Restores it into the engine's CURRENT slot and returns its position (0: none).
inline int ckpt_resume(Q4Engine& E, SlotCkpts& ck, int slot, int common, int T0, uint64_t tick) {
    if (!ck.on()) return 0;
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
