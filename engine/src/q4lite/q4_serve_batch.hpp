// src/q4lite/q4_serve_batch.hpp - `strata-q4-lite --serve --parallel N`: continuous batching over the engine's batch slots (q4_engine.hpp select_slot / forward_batch).
//
// The protocol is the one the Python server already speaks to the other engines (docs/BATCHING.md), on top of the single-request lines of q4_serve.hpp:
//   INFO ... batch_slots=K           the slots the engine runs
//   BGEN <slot> <max_new> [keys] <ids>    read the prompt in <slot> (PP lines, [RESUME n]; the first token comes from the prompt's logits: T <id>, STAT, DONE), then BADM <slot> 1|0
//                                    (1 = the slot goes on decoding).  A free slot only (ERR BGEN: no such free slot).  The slot keeps its conversation: a later BGEN whose prompt extends it reads only the new tokens.
//   BCO <slot> <ids>                 read a prompt into a free slot ahead of its BGEN (the server's STRATA_COALESCE_PREFILL): all the BCO / BGEN prompts that arrived together are read in ONE pass over their rows;
//                                    BCOK <slot> <tokens> when the slot holds it (the logits of its last token are kept: the BGEN with the same prompt reads nothing: RESUME <tokens-1>)
//   BT <slot> <id>                   a token of a decoding slot, one per batched step
//   BDONE <slot> <generated> <stop|length|cancel|nonfinite> <ms>     (generated counts the admission's token)
//   BSTOP <slot>                     end that slot at its next step (BDONE ... cancel)
//   GEN ...                          the single request (slot 0; MTP when loaded) - only while no slot decodes (ERR GEN: batch slots busy)
//   STOP                             ends the request being read / the solo request at its next chunk / token
//   hold=N:ID on GEN / BGEN          (story-engine fork, Q4-HOLD: only with STRATA_Q4_HOLD=1, then READY <ctx> stop hold holdb) the server's thinking budget: the pass ends after N emitted
//                                    tokens (the admission's included) unless token ID (</think>) came first: DONE / BDONE ... hold.  The slot then holds exactly what it emitted but the last
//                                    token, so the server's wrap-up pass (the prompt, those tokens, the wrap-up) continues it and reads only the wrap-up.
// One loop: new requests join between steps; each pass reads one prompt chunk (of the oldest admission, or of all the waiting ones together: one chunk of rows in all), then runs ONE decode step for every decoding slot (dense, hyper-connection,
// router and expert work batched over the slots' tokens; the recurrences per slot).  Greedy rows take the device argmax; sampled rows / penalties use the logits on the host.
// MTP (when loaded) runs for the single request only (the drafter holds one sequence); with the Loop on the engine has one slot and this loop is not used.
#pragma once

#include "q4_batch.hpp"
#include "q4_ckpt.hpp"
#include "q4_serve.hpp"

#include <functional>

namespace strata::q4lite {

inline int q4_serve_batch(Q4Engine& E, const ServeCfg& cfg) {
    using namespace serve_detail;
    const int V = cfg.vocab, max_ctx = cfg.max_ctx, S = E.slots();
    proto("INFO engine=strata-q4-lite-serve-0 arch=qwen4exp_q4_lite backend=cuda model=%s layers=%d vocab=%d chunk=%d session_reuse=1 tier=%s vram_ranks=%d host_ranks=%d spec=%s images=%d image_solo=1 loop=0 batch_slots=%d%s",
          cfg.model_base.c_str(), cfg.layers, V, cfg.chunk, cfg.tier.c_str(), cfg.vram_ranks, cfg.host_ranks, cfg.mtp ? "mtp" : "off", cfg.vision && E.mm_enabled() ? 1 : 0, S, cfg.extra_info.c_str());
    if (cfg.hold) proto("READY %d stop hold holdb", max_ctx);   // Q4-HOLD (story-engine fork)
    else proto("READY %d stop", max_ctx);

    bool mm_dirty = false;   // the engine's M-RoPE table holds a picture request's positions (picture requests run alone, as the single request)
    enum class St { Idle, Prefill, Decode };
    struct Sl {
        St st = St::Idle;
        GenReq q;
        std::vector<int> tok;       // the slot's conversation: the prompt and what it generated (the last token is pending: not fed yet while decoding)
        int fed = 0;                // positions of tok that are resident (== E.slot_pos(k) when valid)
        int T0 = 0, start = 0, done = 0, made = 0, limit = 0, pending = -1, goal = 0;   // goal: where the read of the prompt ends (T0)
        std::mt19937_64 rng;
        double t_prompt0 = 0, t_dec0 = 0, prompt_ms = 0;
        std::vector<float> lg;      // the logits of the prompt's last token (the first token)
        bool stop_req = false;
        bool co = false;            // BCO: the prompt is being read for a BGEN that comes later (no request yet)
        std::vector<float> colg;    // the logits of a BCO prompt's last token, kept for that BGEN (valid while the slot holds exactly that prompt: colg_ok)
        bool colg_ok = false;
        std::string held;           // a BGEN that arrived while the slot was still reading its BCO prompt
        int draft = -1;             // Q4-BMTP: the drafter's proposal for the token after `pending` (-1: none, the next step decodes one token)
        long d_off = 0, d_acc = 0;  // Q4-BMTP: drafts checked / kept in this request's slot steps (BDONE drafts=)
        bool hold_on = false;       // Q4-HOLD: the request's hold=N:ID is on (ID not emitted yet)
        int hold_n = 0, hold_id = -1;
    };
    std::vector<Sl> sl(S);
    std::deque<int> adm;            // slots being read, oldest first
    // Q4-CKPT (story-engine fork, q4_ckpt.hpp): each slot's checkpoints and the marks of the prompt it reads; off (and untouched) without --slot-ckpt
    std::vector<SlotCkpts> ck(S);
    std::vector<CkptMarks> mk(S);
    uint64_t tick = 0;
    for (SlotCkpts& c : ck) c.set_cap(cfg.slot_ckpt);
    PrefixCache pc;                 // Q4-PCACHE (q4_ckpt.hpp): one cache for every slot; off without --prefix-cache
    pc.set_budget_mib(cfg.prefix_cache_mib);
    for (int k = 0; k < S; ++k) ck[static_cast<size_t>(k)].bind(&pc, &sl[static_cast<size_t>(k)].tok);
    LineInput in;
    in.start();
    std::string line, err;
    std::vector<int> cnt;
    std::vector<float> lp_keep;   // Q4-LP: a copy of the logits when penalties change them (lp_row)
    std::unique_ptr<SpecDecoder> spec;
    if (cfg.mtp) spec.reset(new SpecDecoder(E, *cfg.mtp, cfg.spec_k));
    // Q4-BMTP (story-engine fork): the drafter in batch steps.  Every prompt chunk a slot reads goes through the drafter too (its own state per slot, Q4Mtp::init_slots); each
    // decode step then runs a verify segment per decoding slot: its pending token and the drafter's one proposal (E.forward_verify_segments), keeps the proposal when the target
    // agrees (greedy) or by lossless rejection sampling (spec_accept_sampled_host), and runs ONE drafter pass over every slot's kept rows for the next proposals.
    const bool bmtp = cfg.batch_mtp && spec && cfg.mtp && cfg.mtp->slots() >= S;
    const int HDm = cfg.mtp ? cfg.mtp->stream_width() : 0;
    std::vector<int> bm_toks;
    bool bm_fatal = false;   // a drafter call failed inside finish_admission: the loop ends as after any ERR
    // the last chunk of a prompt read in this pass (its rows are still the engine's streams): finish_admission feeds them with the first token and takes the first proposal
    int pf_k = -1, pf_n = 0, pf_p0 = 0;
    const float* pf_R = nullptr;
    const int* pf_ids = nullptr;
    // the drafter reads n rows of slot k (streams R, positions p0 ..): row i's next token is cids[i + 1], the last row's is `next`.  draft_out: the proposal after them
    auto bm_feed = [&](int k, const float* R, int n, int p0, const int* cids, int next, int* draft_out) -> bool {
        bm_toks.assign(cids + 1, cids + n);
        bm_toks.push_back(next);
        return cfg.mtp->step_segments(1, &R, &n, &k, &p0, bm_toks.data(), draft_out, err);
    };
    auto is_eos = [&](int t) { return std::find(cfg.eos.begin(), cfg.eos.end(), t) != cfg.eos.end(); };
    auto any_decode = [&]() { for (const Sl& s : sl) if (s.st == St::Decode) return true; return false; };
    auto any_busy = [&]() { for (const Sl& s : sl) if (s.st != St::Idle) return true; return false; };

    // ---- the single request (GEN): slot 0, the engine's graph decode, MTP when loaded (the loop of q4_serve.hpp, on slot 0's conversation)
    auto solo = [&](const std::string& gline) -> int {
        GenReq q;
        std::string perr;
        in.stop.store(false);
        if (!parse_gen(gline, q, perr)) { proto("ERR %s", perr.c_str()); return 0; }
        const double t_pic0 = now_s();
        MmPrompt mp;
        const int pr = pictures_prepare(E, cfg, q, mp);   // pictures: encoded here, the run expanded, the M-RoPE table built (a single request only: the table is the engine's one)
        if (pr < 0) return 0;
        const bool mm_req = pr > 0;
        const int T0 = static_cast<int>(q.ids.size());
        if (T0 == 0) { proto("ERR empty prompt"); return 0; }
        if (T0 >= max_ctx) { proto("ERR prompt exceeds context (%d of %d)", T0, max_ctx); return 0; }
        for (int t : q.ids) if (t < 0 || t >= V) { proto("ERR token id out of range (vocab %d)", V); return 0; }
        Sl& s = sl[0];
        E.select_slot(0);
        { bool mf = false; if (mm_table_for(E, mm_req, mp, mm_dirty, err, mf)) { s.tok.clear(); s.fed = 0; ck[0].clear(); } if (mf) { proto("ERR image: %s", err.c_str()); return 1; } }
        std::mt19937_64 rng(q.seed ? q.seed : std::random_device{}());
        const int limit = std::min(q.max_new, std::max(0, max_ctx - T0 - 1));
        int common = 0;
        {
            const int m = std::min<int>(static_cast<int>(s.tok.size()), T0);
            while (common < m && s.tok[common] == q.ids[common]) ++common;
        }
        int start = 0;
        if (!mm_req && s.fed > 0 && E.pos() == s.fed && common >= s.fed && s.fed < T0) start = s.fed;
        if (start == 0 && !mm_req && (start = ckpt_resume(E, ck[0], 0, common, T0, ++tick, q.ids, s.fed)) > 0) s.fed = start;   // Q4-CKPT
        if (start == 0) { E.reset(); s.fed = 0; }
        ck[0].keep_upto(start);
        const CkptMarks km = ck[0].on() && !mm_req ? ckpt_marks(q.ids, cfg.turn_tok, q.pin, q.ckpt, ck[0].shared() != nullptr) : CkptMarks{};
        if (spec) spec->resume_at(start);
        s.tok.assign(q.ids.begin(), q.ids.end());
        if (start > 0) proto("RESUME %d", start);
        const double t0 = mm_req ? t_pic0 : now_s();   // the prompt time of a picture request includes encoding the pictures
        int done = start, last_off = 0, last_n = 0;
        bool cancelled = false;
        std::vector<float> lg;
        std::vector<const float*> crow;
        while (done < T0) {
            const int n = std::min(cfg.chunk, T0 - done);
            const bool last = done + n >= T0;
            if (mm_req) chunk_rows(E, mp, done, n, crow);
            if (!last) E.hint_next(q.ids.data() + done + n, std::min(cfg.chunk, T0 - done - n));
            if (!E.forward(q.ids.data() + done, n, last ? 1 : 0, last ? &lg : nullptr, err)) { proto("ERR forward: %s", err.c_str()); return 1; }
            if (spec && !mm_req) {
                if (last) { last_off = done; last_n = n; }
                else if (!spec->chunk(q.ids.data() + done, n, done, q.ids[done + n], err)) { proto("ERR mtp: %s", err.c_str()); return 1; }
            }
            done += n;
            s.fed = done;
            const double ms = (now_s() - t0) * 1000.0;
            proto("PP %d %d %.0f %.1f", done, T0, ms, (done - start) / std::max(1e-9, ms / 1000.0));
            if (!last && ck[0].on() && ckpt_due(km, start, done, std::min(cfg.chunk, T0 - done))) ck[0].save(E, ++tick, 0);   // Q4-CKPT
            if (!last && in.stop.load()) { cancelled = true; break; }
        }
        const double prompt_ms = (now_s() - t0) * 1000.0;
        if (cancelled) {
            proto("STAT prefetch_hit=0 h2d_mb_per_tok=0 ssd_mb_per_tok=0 decode_tps=0 prefill_tps=%.1f", (s.fed - start) / std::max(1e-9, prompt_ms / 1000.0));
            proto("DONE 0 %d %.1f 0.0 cancel 0 0 %d 0 0", T0, prompt_ms, start);
            return 0;
        }
        int made = 0;
        long spec_offered = 0, spec_accepted = 0;   // (story-engine fork) the drafts for DONE, counted as the single-slot loop counts them
        SpecStats sstats;
        const char* finish = "length";
        // Q4-HOLD (story-engine fork): while the hold is on the pass emits at most `cap` tokens (the hold, within the limit) and ends there with "hold", the last token not fed;
        // </think> turns it off and the cap goes back to the limit (the drafted windows read `cap` again at every window and token: SpecDecoder::decode).  Off: cap == limit.
        bool hold_on = cfg.hold && q.hold_n > 0 && q.hold_id >= 0;
        int cap = hold_on ? std::min(limit, q.hold_n) : limit;
        auto hold_seen = [&](int t) { if (hold_on && t == q.hold_id) { hold_on = false; cap = limit; } };
        const double t1 = now_s();
        while (made < limit) {
            if (lg.size() < static_cast<size_t>(V) || !finite_row(lg.data(), V)) { finish = "nonfinite"; break; }
            const float* lpr = lp_row(q, lg, lp_keep);   // Q4-LP
            apply_penalties(lg.data(), V, q, s.tok, cnt);
            const int next = pick(lg.data(), V, q, rng);
            s.tok.push_back(next);
            ++made;
            proto_token(next, q, lpr, V);
            hold_seen(next);
            if (is_eos(next)) { finish = "stop"; break; }
            if (in.stop.load()) { finish = "cancel"; break; }
            if (made >= limit) break;
            if (made >= cap) { finish = "hold"; break; }   // Q4-HOLD
            if (spec && !mm_req && made == 1 && (!q.lp.on() || lp_spec_on())) {   // (Q4-LP: a request with logprobs decodes one token at a time, each from logits on the host; Q4-LPSPEC: or drafts)
                SpecSampling sp;
                sp.temperature = q.temperature; sp.top_p = q.top_p; sp.min_p = q.min_p; sp.top_k = q.top_k; sp.seed = q.seed;
                sp.pen_repeat = q.pen_repeat; sp.pen_freq = q.pen_freq; sp.pen_present = q.pen_present; sp.pen_last_n = q.pen_last_n; sp.pen_from = q.pen_from;
                SpecDecoder::DecodeEnd end = SpecDecoder::DecodeEnd::Done;
                auto go_on = [&](int t) {
                    hold_seen(t);
                    if (is_eos(t)) { finish = "stop"; return false; }
                    if (in.stop.load()) { finish = "cancel"; return false; }
                    return true;
                };
                if (q.lp.on()) spec->emit_row = [&](int t, const float* row) { proto_token(t, q, row, V); return go_on(t); };   // (Q4-LPSPEC) T and LP from the window row
                const bool spec_ok = spec->start(q.ids.data() + last_off, last_n, last_off, next, err) &&
                                     spec->decode(s.tok, made, cap, sp, rng,
                                                  [&](int t) { proto("T %d", t); return go_on(t); },
                                                  [&]() { if (in.stop.load()) { finish = "cancel"; return true; } return false; }, &sstats, end, err);
                spec->emit_row = nullptr;
                if (!spec_ok) {
                    proto("ERR mtp: %s", err.c_str());
                    return 1;
                }
                for (int j = 0; j < 8; ++j) { spec_offered += sstats.tried[j]; spec_accepted += sstats.accepted[j]; }   // (story-engine fork) as q4_serve.hpp
                spec_offered += sstats.ext_drafted; spec_accepted += sstats.ext_accepted;
                s.fed = E.pos();
                if (end == SpecDecoder::DecodeEnd::Done && hold_on && made >= cap && made < limit) finish = "hold";   // Q4-HOLD: the windows stopped at the cut
                if (end != SpecDecoder::DecodeEnd::NeedPlain) break;
                if (!E.forward(&s.tok.back(), 1, 1, &lg, err)) { proto("ERR forward: %s", err.c_str()); return 1; }
                s.fed = E.pos();
                continue;
            }
            if (!E.forward(&next, 1, 1, &lg, err)) { proto("ERR forward: %s", err.c_str()); return 1; }
            s.fed = E.pos();
        }
        const double decode_ms = (now_s() - t1) * 1000.0;
        if (std::string(finish) == "nonfinite") { s.tok.clear(); s.fed = 0; E.reset(); if (spec) spec->reset(); ck[0].clear(); }
        proto("STAT prefetch_hit=0 h2d_mb_per_tok=%.2f ssd_mb_per_tok=0 decode_tps=%.2f prefill_tps=%.1f", cfg.h2d_mb_per_tok, made > 1 ? (made - 1) / std::max(1e-9, decode_ms / 1000.0) : 0.0,
              T0 - start > 0 ? (T0 - start) / std::max(1e-9, prompt_ms / 1000.0) : 0.0);
        proto("DONE %d %d %.1f %.1f %s %ld %ld %d 0 0", made, T0, prompt_ms, decode_ms, finish, spec_accepted, spec_offered, start);
        return 0;
    };

    // ---- BGEN: take a free slot, set the request up (prefix reuse), queue it for its prompt chunks
    std::function<bool(int, bool)> finish_admission;   // (declared first: a BGEN whose prompt a BCO already read finishes at once)
    auto admit = [&](const std::string& bline, bool co) {
        const size_t p1 = bline.find(' ');
        const size_t p2 = p1 == std::string::npos ? p1 : bline.find(' ', p1 + 1);
        if (p2 == std::string::npos) { proto(co ? "ERR expected: BCO <slot> <ids>" : "ERR expected: BGEN <slot> <max_new> [key=value ...] <ids>"); return; }
        const int k = std::atoi(bline.substr(p1 + 1, p2 - p1 - 1).c_str());
        GenReq q;
        std::string perr;
        if (!parse_gen((co ? "GEN 1" : "GEN") + bline.substr(p2), q, perr)) { proto("ERR %s", perr.c_str()); return; }
        if (k < 0 || k >= S || sl[k].st != St::Idle) { proto(co ? "ERR BCO: no such free slot" : "ERR BGEN: no such free slot"); return; }
        if (q.has_image) { proto("ERR image: a picture request runs as a single request (GEN) while no other request is running"); return; }
        if (mm_dirty) {   // the last single request was a picture: the identity table back, and slot 0 starts over (its cells were rotated by the picture's positions)
            std::string e2;
            bool mf = false;
            const MmPrompt none;
            mm_table_for(E, false, none, mm_dirty, e2, mf);
            if (mf) { proto("ERR image: %s", e2.c_str()); return; }
            sl[0].tok.clear(); sl[0].fed = 0; sl[0].colg_ok = false; ck[0].clear();
        }
        const int T0 = static_cast<int>(q.ids.size());
        if (T0 == 0) { proto("ERR empty prompt"); return; }
        if (T0 >= max_ctx) { proto("ERR prompt exceeds context (%d of %d)", T0, max_ctx); return; }
        for (int t : q.ids) if (t < 0 || t >= V) { proto("ERR token id out of range (vocab %d)", V); return; }
        if (!co) in.stop.store(false);   // a STOP that ended the single request just before this BGEN (the server stops the solo request and re-sends it as a slot) must not cancel this admission
        Sl& s = sl[k];
        int common = 0;
        {
            const int m = std::min<int>(static_cast<int>(s.tok.size()), T0);
            while (common < m && s.tok[common] == q.ids[common]) ++common;
        }
        // the slot already holds exactly this prompt (a BCO read it, the logits of its last token are kept)
        const bool same = s.colg_ok && s.fed == T0 && static_cast<int>(s.tok.size()) == T0 && common == T0 && E.slot_pos(k) == T0 && s.colg.size() >= static_cast<size_t>(V);
        if (co && same) { proto("BCOK %d %d", k, T0); return; }
        s.q = q;
        s.rng.seed(q.seed ? q.seed : std::random_device{}());
        s.T0 = T0;
        s.limit = std::min(q.max_new, std::max(0, max_ctx - T0 - 1));
        s.made = 0;
        s.hold_on = cfg.hold && q.hold_n > 0 && q.hold_id >= 0;   // Q4-HOLD
        s.hold_n = q.hold_n;
        s.hold_id = q.hold_id;
        s.stop_req = false;
        s.t_prompt0 = now_s();
        s.co = co;
        s.goal = T0;
        s.draft = -1;   // Q4-BMTP
        s.d_off = s.d_acc = 0;
        if (same) {   // nothing to read: the first token comes from the kept logits
            s.start = T0 - 1;
            s.done = T0;
            s.lg = std::move(s.colg);
            s.colg_ok = false;
            s.st = St::Prefill;
            adm.push_back(k);
            s.prompt_ms = (now_s() - s.t_prompt0) * 1000.0;
            proto("RESUME %d", s.start);
            proto("PP %d %d %.0f %.1f", T0, T0, s.prompt_ms, 0.0);
            finish_admission(k, false);
            return;
        }
        s.colg_ok = false;
        s.colg.clear();
        s.colg.shrink_to_fit();
        int start = 0;
        if (s.fed > 0 && E.slot_pos(k) == s.fed && common >= s.fed && s.fed < T0) start = s.fed;
        E.select_slot(k);
        if (start == 0 && (start = ckpt_resume(E, ck[k], k, common, T0, ++tick, q.ids, s.fed)) > 0) s.fed = start;   // Q4-CKPT
        if (start == 0) { E.reset(); s.fed = 0; }
        ck[k].keep_upto(start);
        mk[k] = ck[k].on() ? ckpt_marks(q.ids, cfg.turn_tok, q.pin, q.ckpt, ck[k].shared() != nullptr) : CkptMarks{};
        if (bmtp) {   // Q4-BMTP: the slot's drafter state follows its conversation (a gap only costs draft quality); a new one starts it empty
            if (start == 0) { if (k == 0) spec->reset(); else cfg.mtp->reset_slot(k); }
        } else if (k == 0 && spec) spec->reset();   // slot 0 is about to move without the drafter
        s.tok.assign(q.ids.begin(), q.ids.end());
        s.start = start;
        s.done = start;
        s.lg.clear();
        s.st = St::Prefill;
        if (start > 0 && !co) proto("RESUME %d", start);
        adm.push_back(k);
    };

    // the end of an admission: the first token from the prompt's logits, then DONE and BADM
    finish_admission = [&](int k, bool cancelled) -> bool {
        Sl& s = sl[k];
        adm.erase(std::find(adm.begin(), adm.end(), k));
        const char* finish = "length";
        int made = 0;
        if (cancelled) {
            proto("STAT prefetch_hit=0 h2d_mb_per_tok=0 ssd_mb_per_tok=0 decode_tps=0 prefill_tps=%.1f", (s.fed - s.start) / std::max(1e-9, s.prompt_ms / 1000.0));
            proto("DONE 0 %d %.1f 0.0 cancel 0 0 %d 0 0", s.T0, s.prompt_ms, s.start);
            proto("BADM %d 0", k);
            s.st = St::Idle;
            return true;
        }
        bool goes_on = false;
        if (s.limit < 1) {
            finish = "length";
        } else if (s.lg.size() < static_cast<size_t>(V) || !finite_row(s.lg.data(), V)) {
            finish = "nonfinite";
        } else {
            const float* lpr = lp_row(s.q, s.lg, lp_keep);   // Q4-LP
            apply_penalties(s.lg.data(), V, s.q, s.tok, cnt);
            const int next = pick(s.lg.data(), V, s.q, s.rng);
            s.tok.push_back(next);
            made = 1;
            s.made = 1;
            proto_token(next, s.q, lpr, V);
            if (s.hold_on && next == s.hold_id) s.hold_on = false;   // Q4-HOLD
            if (is_eos(next)) finish = "stop";
            else if (s.limit <= 1) finish = "length";
            else if (s.hold_on && s.hold_n <= 1) finish = "hold";   // Q4-HOLD: the cut at the first token
            else if (in.stop.load()) finish = "cancel";
            else { goes_on = true; s.pending = next; }
        }
        if (bmtp && goes_on && pf_k == k && pf_R) {   // Q4-BMTP: the prompt's last chunk through the drafter, with the first token: the first proposal
            if (!bm_feed(k, pf_R, pf_n, pf_p0, pf_ids, s.pending, &s.draft)) { proto("ERR mtp: %s", err.c_str()); bm_fatal = true; s.draft = -1; }
        }
        if (pf_k == k) { pf_k = -1; pf_R = nullptr; }
        if (std::string(finish) == "nonfinite") { s.tok.clear(); s.fed = 0; E.select_slot(k); E.reset(); ck[k].clear(); }
        proto("STAT prefetch_hit=0 h2d_mb_per_tok=%.2f ssd_mb_per_tok=0 decode_tps=0.00 prefill_tps=%.1f", cfg.h2d_mb_per_tok,
              s.T0 - s.start > 0 ? (s.T0 - s.start) / std::max(1e-9, s.prompt_ms / 1000.0) : 0.0);
        proto("DONE %d %d %.1f 0.0 %s 0 0 %d 0 0", made, s.T0, s.prompt_ms, finish, s.start);
        proto("BADM %d %d", k, goes_on ? 1 : 0);
        if (goes_on) { s.st = St::Decode; s.t_dec0 = now_s(); }
        else s.st = St::Idle;
        return true;
    };

    auto end_slot = [&](int k, const char* finish) {
        Sl& s = sl[k];
        if (bmtp) proto("BDONE %d %d %s %.1f drafts=%ld:%ld", k, s.made, finish, (now_s() - s.t_dec0) * 1000.0, s.d_off, s.d_acc);   // Q4-BMTP: drafts=<checked>:<kept> (the server reads them)
        else proto("BDONE %d %d %s %.1f", k, s.made, finish, (now_s() - s.t_dec0) * 1000.0);
        if (std::string(finish) == "nonfinite") { s.tok.clear(); s.fed = 0; E.select_slot(k); E.reset(); ck[k].clear(); }
        s.st = St::Idle;
    };

    auto handle = [&](const std::string& l) -> int {   // 0 go on, 1 quit, 2 fatal
        if (l == "QUIT") return 1;
        if (l.empty()) return 0;
        if (l.rfind("BGEN ", 0) == 0) {
            const int k = std::atoi(l.c_str() + 5);
            if (k >= 0 && k < S && sl[k].st == St::Prefill && sl[k].co) { sl[k].held = l; return 0; }   // the slot is still reading its BCO prompt: the BGEN follows it
            admit(l, false);
            return 0;
        }
        if (l.rfind("BCO ", 0) == 0) { admit(l, true); return 0; }
        if (l.rfind("BSTOP ", 0) == 0) {
            const int k = std::atoi(l.c_str() + 6);
            if (k >= 0 && k < S) sl[k].stop_req = true;
            return 0;
        }
        if (l.rfind("BYIELD ", 0) == 0) return 0;   // (a prompt being read does not give way: it finishes)
        if (l.rfind("GEN ", 0) == 0) {
            if (any_busy()) { proto("ERR GEN: batch slots busy"); return 0; }
            return solo(l) ? 2 : 0;
        }
        proto("ERR expected: GEN / BGEN / BSTOP <slot> / STOP / QUIT");
        return 0;
    };

    std::vector<int> rows, ids, am, jk, jn, jw, jids;
    std::vector<float> lgall, jl;
    int dstep_pass = 0;             // Q4-DSTEP: passes since the last chunk read while a background read gives way

    // ---- Q4-BMTP: one decode step of every decoding slot with the drafter.  Segment j = slot vs[j]: its pending token, and the slot's proposal when it has one and there is room
    // for two tokens (the limit, the context).  The target's rows decide what stays (greedy: the proposal when it is the target's token; sampled: lossless rejection sampling
    // with the proposal as a point mass, as the single request's host-accept cycle), the engine keeps that many, and ONE drafter pass over the kept rows of the slots that go on
    // gives their next proposals.  Every token comes out as a BT line, with its LP from the row it was decided from.
    std::vector<int> vs, vl, vids, vam, vkeep, vp0, vrow0, prod, pn, fk, fn, fp, ftok, fdraft;
    std::vector<const float*> fR;
    std::vector<std::string> vlp;
    std::vector<float> acc_copy;
    std::vector<int> acc_scratch, acc_hist;
    auto bmtp_step = [&]() -> int {
        vs.clear(); vl.clear(); vids.clear(); vp0.clear(); vrow0.clear();
        bool need_lg = false;
        for (int k = 0; k < S; ++k) {
            Sl& s = sl[k];
            if (s.st != St::Decode) continue;
            if (s.stop_req) { end_slot(k, "cancel"); continue; }
            const int cap = s.hold_on ? std::min(s.limit, s.hold_n) : s.limit;   // Q4-HOLD: no proposal when its token would pass the cut
            const bool dr = s.draft >= 0 && cap - s.made >= 2 && E.slot_pos(k) + 2 <= max_ctx;
            vs.push_back(k);
            vl.push_back(dr ? 2 : 1);
            vp0.push_back(E.slot_pos(k));
            vrow0.push_back(static_cast<int>(vids.size()));
            vids.push_back(s.pending);
            if (dr) vids.push_back(s.draft);
            need_lg = need_lg || s.q.temperature > 0.0f || s.q.has_penalty() || s.q.lp.on();
        }
        if (vs.empty()) return 0;
        const int nseg = static_cast<int>(vs.size()), N = static_cast<int>(vids.size());
        vam.assign(N, -1);
        if (!E.forward_verify_segments(vs.data(), vl.data(), nseg, vids.data(), need_lg ? &lgall : nullptr, vam.data(), err)) { proto("ERR forward: %s", err.c_str()); return 1; }
        vkeep.assign(nseg, 1);
        prod.assign(2 * static_cast<size_t>(nseg), -1);
        pn.assign(nseg, 0);
        vlp.assign(2 * static_cast<size_t>(nseg), std::string());
        for (int j = 0; j < nseg; ++j) {
            Sl& s = sl[vs[j]];
            const int n = vl[j], r0 = vrow0[j];
            const bool samp = s.q.temperature > 0.0f || s.q.has_penalty();
            const bool rows_used = need_lg && (samp || s.q.lp.on());
            bool fin = true;
            if (rows_used)
                for (int i = 0; i < n && fin; ++i) fin = finite_row(lgall.data() + static_cast<size_t>(r0 + i) * V, V);
            if (!fin) continue;   // pn[j] = 0: the slot ends "nonfinite" below (keep 1)
            int keep = 1;
            if (samp && n == 1) {   // as the plain batch step
                float* row = lgall.data() + static_cast<size_t>(r0) * V;
                const float* lpr = row;
                if (s.q.lp.on() && s.q.has_penalty()) { lp_keep.assign(row, row + V); lpr = lp_keep.data(); }   // (before the penalties change the row)
                apply_penalties(row, V, s.q, s.tok, cnt);
                prod[2 * j] = pick(row, V, s.q, s.rng);
                if (s.q.lp.on()) vlp[2 * j] = lp_line_fast(lpr, V, prod[2 * j], s.q.lp);
            } else {
                if (samp) {
                    SpecSampling sp;
                    sp.temperature = s.q.temperature; sp.top_p = s.q.top_p; sp.min_p = s.q.min_p; sp.top_k = s.q.top_k; sp.seed = s.q.seed;
                    sp.pen_repeat = s.q.pen_repeat; sp.pen_freq = s.q.pen_freq; sp.pen_present = s.q.pen_present; sp.pen_last_n = s.q.pen_last_n; sp.pen_from = s.q.pen_from;
                    const int win[2] = {s.pending, s.draft};
                    int next = -1;
                    spec_accept_sampled_host(lgall.data() + static_cast<size_t>(r0) * V, n, V, win, sp, s.tok, s.rng, acc_copy, acc_scratch, acc_hist, keep, next);
                    if (keep == 2) { prod[2 * j] = s.draft; prod[2 * j + 1] = next; } else prod[2 * j] = next;
                } else if (n == 2 && vam[r0] == s.draft) {
                    keep = 2;
                    prod[2 * j] = s.draft;
                    prod[2 * j + 1] = vam[r0 + 1];
                } else {
                    prod[2 * j] = vam[r0];
                }
                if (s.q.lp.on())   // (the rows are untouched: the host accept copies them)
                    for (int i = 0; i < keep; ++i) vlp[2 * j + i] = lp_line_fast(lgall.data() + static_cast<size_t>(r0 + i) * V, V, prod[2 * j + i], s.q.lp);
            }
            if (n == 2) { ++s.d_off; if (keep == 2) ++s.d_acc; }
            vkeep[j] = keep;
            pn[j] = keep;
        }
        if (!E.verify_segments_commit(vkeep.data(), err)) { proto("ERR forward: %s", err.c_str()); return 1; }
        // the slots that go on after this step: their kept rows through the drafter (row i's next token is prod[i]), one pass, the next proposals
        fk.clear(); fn.clear(); fp.clear(); ftok.clear(); fR.clear();
        std::vector<int> fseg;
        for (int j = 0; j < nseg; ++j) {
            const Sl& s = sl[vs[j]];
            if (pn[j] == 0) continue;
            bool goes_on = true;
            for (int i = 0; i < pn[j] && goes_on; ++i) goes_on = !is_eos(prod[2 * j + i]) && s.made + i + 1 < s.limit;
            if (!goes_on || s.made + pn[j] + 1 >= s.limit) continue;   // (no step with a proposal is left for it either)
            fk.push_back(vs[j]);
            fn.push_back(pn[j]);
            fp.push_back(vp0[j]);
            fR.push_back(E.streams_dev() + static_cast<size_t>(vrow0[j]) * HDm);
            for (int i = 0; i < pn[j]; ++i) ftok.push_back(prod[2 * j + i]);
            fseg.push_back(j);
        }
        fdraft.assign(fk.size(), -1);
        if (!fk.empty() && !cfg.mtp->step_segments(static_cast<int>(fk.size()), fR.data(), fn.data(), fk.data(), fp.data(), ftok.data(), fdraft.data(), err)) {
            proto("ERR mtp: %s", err.c_str());
            return 1;
        }
        for (int j = 0; j < nseg; ++j) {
            const int k = vs[j];
            Sl& s = sl[k];
            s.fed = E.slot_pos(k);
            s.draft = -1;
            if (pn[j] == 0) { end_slot(k, "nonfinite"); continue; }
            for (size_t f = 0; f < fseg.size(); ++f) if (fseg[f] == j) s.draft = fdraft[f];
            bool ended = false;
            for (int i = 0; i < pn[j] && !ended; ++i) {
                const int t = prod[2 * j + i];
                s.tok.push_back(t);
                ++s.made;
                if (vlp[2 * j + i].empty()) proto("BT %d %d", k, t);
                else proto("BT %d %d %s", k, t, vlp[2 * j + i].c_str());
                if (s.hold_on && t == s.hold_id) s.hold_on = false;   // Q4-HOLD
                if (is_eos(t)) { end_slot(k, "stop"); ended = true; }
                else if (s.made >= s.limit) { end_slot(k, "length"); ended = true; }
                else if (s.hold_on && s.made >= s.hold_n) { end_slot(k, "hold"); ended = true; }   // Q4-HOLD: the slot holds all it emitted but this token
            }
            if (!ended) s.pending = prod[2 * j + pn[j] - 1];
        }
        return 0;
    };
    for (;;) {
        // ---- lines: block when there is nothing to run, otherwise take what has arrived
        if (!any_busy()) {
            if (!in.next(line)) break;
            const int h = handle(line);
            if (h == 1) break;
            if (h == 2) return 1;
            continue;
        }
        bool quit = false;
        while (in.try_next(line)) {
            const int h = handle(line);
            if (h == 1) { quit = true; break; }
            if (h == 2) return 1;
        }
        if (quit || (in.at_eof() && !any_busy())) break;

        // ---- Q4-DSTEP (story-engine fork): with --decode-steps K > 1, while only background prompts (bg=1) wait to be read and a foreground answer is being
        // streamed, a chunk is read every K-th pass and the passes between run the decode step alone.  One chunk (about 120 ms at 256 tokens) per decode step
        // held a streamed answer to about 8 tok/s beside a long read; K steps per chunk give it up to K times that, and the background read takes longer.  The
        // chunks themselves are the same (the same grid, the same checkpoints).  K = 1, nothing marked, a foreground prompt waiting or a stop: every pass reads.
        bool read_now = true;
        if (cfg.decode_steps > 1 && !adm.empty() && !in.stop.load()) {
            bool fg_dec = false, all_bg = true;
            for (const Sl& s : sl) if (s.st == St::Decode && !s.stop_req && !s.q.bg) fg_dec = true;
            for (int k : adm) if (!sl[k].q.bg || sl[k].stop_req) all_bg = false;
            if (fg_dec && all_bg) read_now = ++dstep_pass >= cfg.decode_steps;
        }
        if (read_now) dstep_pass = 0;
        pf_k = -1;   // Q4-BMTP: (a chunk read below sets it; finish_admission takes it in the same pass)
        pf_R = nullptr;

        // ---- one prompt chunk of the oldest admission
        if (read_now && (adm.size() > 1 || (adm.size() == 1 && sl[adm.front()].co))) {
            // several prompts at once (BGEN / BCO lines that arrived together): ONE pass over the rows of all of them, so every routed expert and dense weight is read once for all the prompts.
            // The pass holds at most one chunk of rows; the shortest remainders are served in full, the longer ones share what is left.
            std::vector<int> order(adm.begin(), adm.end());
            std::stable_sort(order.begin(), order.end(), [&](int a, int b) { return sl[a].goal - sl[a].done < sl[b].goal - sl[b].done; });
            int left = cfg.chunk, cnt = static_cast<int>(order.size());
            jk.clear(); jn.clear(); jw.clear(); jids.clear();
            for (int k : order) {
                const Sl& s = sl[k];
                const int share = std::max(1, left / cnt--);
                int take = std::min(std::min(s.goal - s.done, share), left);
                if (ck[k].on())   // Q4-CKPT: this read's rows are split by share already; a segment also ends at a mark, where its checkpoint is taken
                    for (int m : mk[k].m) if (m > s.done && m < s.done + take) take = m - s.done;
                if (take < 1) continue;
                left -= take;
                jk.push_back(k);
                jn.push_back(take);
                jw.push_back(s.done + take >= s.goal ? 1 : 0);
                jids.insert(jids.end(), s.q.ids.begin() + s.done, s.q.ids.begin() + s.done + take);
            }
            jl.clear();
            if (!E.forward_segments(jk.data(), jn.data(), jw.data(), static_cast<int>(jk.size()), jids.data(), &jl, err)) { proto("ERR forward: %s", err.c_str()); return 1; }
            int lr = 0;
            const double tnow = now_s();
            bool stopped = false;
            int prow = 0;   // Q4-BMTP: the first row of segment j in the pass
            for (size_t j = 0; j < jk.size(); ++j) {
                const int k = jk[j];
                Sl& s = sl[k];
                if (bmtp) {   // Q4-BMTP: the segment's rows through the drafter; a prompt's last row waits for its first token (finish_admission)
                    const int d0 = s.done, n = jn[j];
                    const float* R = E.streams_dev() + static_cast<size_t>(prow) * HDm;
                    bool ok = true;
                    if (!jw[j]) ok = bm_feed(k, R, n, d0, s.q.ids.data() + d0, s.q.ids[d0 + n], nullptr);
                    else if (!s.co) { pf_k = k; pf_R = R; pf_n = n; pf_p0 = d0; pf_ids = s.q.ids.data() + d0; }
                    else if (n > 1) ok = bm_feed(k, R, n - 1, d0, s.q.ids.data() + d0, s.q.ids[d0 + n - 1], nullptr);   // a BCO prompt: its first token comes with the BGEN later
                    if (!ok) { proto("ERR mtp: %s", err.c_str()); return 1; }
                }
                prow += jn[j];
                s.done += jn[j];
                s.fed = s.done;
                const float* row = jw[j] ? jl.data() + static_cast<size_t>(lr++) * V : nullptr;
                if (s.co) {
                    if (!jw[j] && ck[k].on() && ckpt_due(mk[k], s.start, s.done, 0) && E.select_slot(k)) ck[k].save(E, ++tick, k);   // Q4-CKPT
                    if (!jw[j]) continue;
                    s.colg.assign(row, row + V);
                    s.colg_ok = true;
                    s.co = false;
                    s.st = St::Idle;
                    adm.erase(std::find(adm.begin(), adm.end(), k));
                    proto("BCOK %d %d", k, s.T0);
                    if (!s.held.empty()) { std::string h = std::move(s.held); s.held.clear(); admit(h, false); }
                    continue;
                }
                s.prompt_ms = (tnow - s.t_prompt0) * 1000.0;
                proto("PP %d %d %.0f %.1f", s.done, s.T0, s.prompt_ms, (s.done - s.start) / std::max(1e-9, s.prompt_ms / 1000.0));
                if (!jw[j] && ck[k].on() && ckpt_due(mk[k], s.start, s.done, 0) && E.select_slot(k)) ck[k].save(E, ++tick, k);   // Q4-CKPT
                if (jw[j]) { s.lg.assign(row, row + V); finish_admission(k, false); }
                else if (s.stop_req) finish_admission(k, true);
                else if (in.stop.load() && !stopped) { stopped = true; finish_admission(k, true); }   // STOP ends the oldest prompt still being read
            }
            if (stopped) in.stop.store(false);
        } else if (read_now && !adm.empty()) {
            const int k = adm.front();
            Sl& s = sl[k];
            E.select_slot(k);
            const int n = std::min(cfg.chunk, s.T0 - s.done);
            const bool last = s.done + n >= s.T0;
            if (!last) E.hint_next(s.q.ids.data() + s.done + n, std::min(cfg.chunk, s.T0 - s.done - n));
            s.lg.clear();
            if (!E.forward(s.q.ids.data() + s.done, n, last ? 1 : 0, last ? &s.lg : nullptr, err)) { proto("ERR forward: %s", err.c_str()); return 1; }
            if (bmtp) {   // Q4-BMTP: the chunk through the drafter; the prompt's last chunk waits for its first token (finish_admission)
                const int d0 = s.done;
                if (!last) { if (!bm_feed(k, E.streams_dev(), n, d0, s.q.ids.data() + d0, s.q.ids[d0 + n], nullptr)) { proto("ERR mtp: %s", err.c_str()); return 1; } }
                else { pf_k = k; pf_R = E.streams_dev(); pf_n = n; pf_p0 = d0; pf_ids = s.q.ids.data() + d0; }
            }
            s.done += n;
            s.fed = s.done;
            s.prompt_ms = (now_s() - s.t_prompt0) * 1000.0;
            proto("PP %d %d %.0f %.1f", s.done, s.T0, s.prompt_ms, (s.done - s.start) / std::max(1e-9, s.prompt_ms / 1000.0));
            if (!last && ck[k].on() && ckpt_due(mk[k], s.start, s.done, std::min(cfg.chunk, s.T0 - s.done))) ck[k].save(E, ++tick, k);   // Q4-CKPT
            if (last) finish_admission(k, false);
            else if (in.stop.load() || s.stop_req) { in.stop.store(false); finish_admission(k, true); }
        }

        if (bm_fatal) return 1;   // Q4-BMTP: a drafter call failed in finish_admission (its ERR is out)
        if (bmtp) {   // Q4-BMTP: the decode step with the drafter while at most batch_mtp_max slots decode; more: the plain step below, without proposals (the drafters skip those positions)
            int ndec = 0;
            for (const Sl& s : sl) if (s.st == St::Decode && !s.stop_req) ++ndec;
            if (ndec <= cfg.batch_mtp_max) {
                if (bmtp_step()) return 1;
                continue;
            }
            for (Sl& s : sl) s.draft = -1;
        }

        // ---- one decode step for every decoding slot
        rows.clear();
        ids.clear();
        bool need_lg = false;
        for (int k = 0; k < S; ++k) {
            Sl& s = sl[k];
            if (s.st != St::Decode) continue;
            if (s.stop_req) { end_slot(k, "cancel"); continue; }
            rows.push_back(k);
            ids.push_back(s.pending);
            need_lg = need_lg || s.q.temperature > 0.0f || s.q.has_penalty() || s.q.lp.on();   // (Q4-LP: a slot that asked writes each token's LP from the logits on the host)
        }
        if (rows.empty()) continue;
        const int B = static_cast<int>(rows.size());
        am.assign(B, -1);
        if (!E.forward_batch(rows.data(), ids.data(), B, need_lg ? &lgall : nullptr, err, am.data())) { proto("ERR forward: %s", err.c_str()); return 1; }
        if (rows.front() == 0 && spec && !bmtp) spec->reset();   // (Q4-BMTP: slot 0's drafter keeps its rows; the positions of this step are a gap)
        for (int r = 0; r < B; ++r) {
            const int k = rows[r];
            Sl& s = sl[k];
            s.fed = E.slot_pos(k);
            int next = am[r];
            std::string lpl;   // Q4-LP: the token's LP line, on its BT line (a greedy row keeps the device's argmax)
            if (need_lg && (s.q.temperature > 0.0f || s.q.has_penalty() || s.q.lp.on())) {
                float* row = lgall.data() + static_cast<size_t>(r) * V;
                if (!finite_row(row, V)) { end_slot(k, "nonfinite"); continue; }
                const float* lpr = row;
                if (s.q.lp.on() && s.q.has_penalty()) { lp_keep.assign(row, row + V); lpr = lp_keep.data(); }   // (before the penalties change the row)
                if (s.q.temperature > 0.0f || s.q.has_penalty()) {
                    apply_penalties(row, V, s.q, s.tok, cnt);
                    next = pick(row, V, s.q, s.rng);
                }
                if (s.q.lp.on()) lpl = lp_line_fast(lpr, V, next, s.q.lp);
            }
            s.tok.push_back(next);
            ++s.made;
            if (lpl.empty()) proto("BT %d %d", k, next);
            else proto("BT %d %d %s", k, next, lpl.c_str());
            if (s.hold_on && next == s.hold_id) s.hold_on = false;   // Q4-HOLD
            if (is_eos(next)) end_slot(k, "stop");
            else if (s.made >= s.limit) end_slot(k, "length");
            else if (s.hold_on && s.made >= s.hold_n) end_slot(k, "hold");   // Q4-HOLD
            else s.pending = next;
        }
    }
    return 0;
}

}  // namespace strata::q4lite
