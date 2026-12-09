// src/q4lite/q4_lp.hpp - LP lines (story-engine fork, docs/STORY_ENGINE_PLAN.md phase 3): `logprobs=K` / `allowed=a,b,c` on a GEN / BGEN line.
//
// After the `T <id>` of a token made from the logits on the host, one line in the Strata engine's format (engine/src/program/generate.cpp emit_lp_line), so the
// server's one reader (serve/server_parts/openai_api.py LogprobEntries) serves this engine too:
//   LP <logprob of the token> [<id>:<logprob> ...]
// from the token's logits before penalties, temperature and the sampling cuts.  The ids: those of allowed= (the token itself left out; the server renormalises
// over them), else the K most likely (0..20; the token can be one of them).  "LP nan" when the row is missing or the token is out of range.
// Which tokens get one: the first token of every request (the prompt's logits: the single request and every slot's admission) and each later token of the
// single request (its decode runs one token at a time when logprobs are asked: MTP windows keep no logits on the host; with STRATA_Q4_LP_SPEC=1 it drafts in the
// host-accept cycle instead, each token's line from the window row it was decided from, lp_spec_on below).  A slot's `BT` tokens carry theirs on
// the BT line itself, `BT <slot> <id> LP <logprob> [<id>:<logprob> ...]` (value probabilities: INFO bt_logprobs=1; the server asks a slot for logprobs past
// the first token only then).  A request without logprobs= never reaches this file.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

namespace strata::q4lite {

struct LpAsk {
    int k = -1;                    // logprobs=K: -1 = not asked (no LP lines)
    std::vector<int> allowed;      // allowed=a,b,c: only these ids on the line
    bool on() const { return k >= 0; }
};

// (story-engine fork, Q4-LPSPEC) STRATA_Q4_LP_SPEC=1: the single request with logprobs= drafts with the MTP drafter, its LP lines from the windows' logits
// (q4_mtp.hpp SpecDecoder::emit_row); unset or 0: it decodes one token at a time, as before
inline bool lp_spec_on() {
    static const bool on = [] { const char* e = std::getenv("STRATA_Q4_LP_SPEC"); return e != nullptr && e[0] != '\0' && e[0] != '0'; }();
    return on;
}

// one key of a GEN line: true when it was ours (logprobs / allowed)
inline bool lp_key(const std::string& key, const std::string& val, LpAsk& a) {
    if (key == "logprobs") {
        const int k = std::atoi(val.c_str());
        a.k = k < 0 ? -1 : std::min(k, 20);
        return true;
    }
    if (key == "allowed") {
        a.allowed.clear();
        size_t p = 0;
        while (p < val.size()) {
            char* e = nullptr;
            const long v = std::strtol(val.c_str() + p, &e, 10);
            if (e == val.c_str() + p) break;
            a.allowed.push_back(static_cast<int>(v));
            p = static_cast<size_t>(e - val.c_str());
            if (p < val.size() && val[p] == ',') ++p;
        }
        return true;
    }
    return false;
}

// the LP line of `token` from its logits `row` (V of them), without the newline
inline std::string lp_line(const float* row, int V, int token, const LpAsk& a) {
    if (row == nullptr || token < 0 || token >= V) return "LP nan";
    float mx = -INFINITY;
    for (int v = 0; v < V; ++v) mx = std::max(mx, row[v]);
    double se = 0.0;
    for (int v = 0; v < V; ++v) se += std::exp(static_cast<double>(row[v]) - static_cast<double>(mx));
    const double lse = static_cast<double>(mx) + std::log(se);
    std::string out;
    char b[48];
    std::snprintf(b, sizeof b, "LP %.6f", static_cast<double>(row[token]) - lse);
    out += b;
    if (!a.allowed.empty()) {
        for (const int id : a.allowed) {
            if (id == token || id < 0 || id >= V) continue;
            std::snprintf(b, sizeof b, " %d:%.6f", id, static_cast<double>(row[id]) - lse);
            out += b;
        }
        return out;
    }
    if (a.k > 0) {
        static std::vector<int> ord;
        ord.resize(static_cast<size_t>(V));
        for (int v = 0; v < V; ++v) ord[static_cast<size_t>(v)] = v;
        const int kk = std::min(a.k, V);
        std::partial_sort(ord.begin(), ord.begin() + kk, ord.end(), [&](int x, int y) { return row[x] > row[y]; });
        for (int j = 0; j < kk; ++j) {
            std::snprintf(b, sizeof b, " %d:%.6f", ord[static_cast<size_t>(j)], static_cast<double>(row[ord[static_cast<size_t>(j)]]) - lse);
            out += b;
        }
    }
    return out;
}

// Q4-LP for every token of a reply (story-engine fork: storyaiapp's value probabilities): the same line, quicker.  The log-sum-exp adds only the logits within
// 30 of the largest (the others add at most V * e^-30 of the sum, 2.3e-8 for Qwen4's 248,320 ids: below the 6 decimals written) and the K most likely come from
// one pass that keeps a short sorted list, not from sorting the whole vocabulary: 0.59 ms a line against 0.97 (q4_lp_test.cpp, -O3, 248,320 ids, the build
// image on an i9-13900KF).  allowed= takes lp_line (its ids are few already).
inline std::string lp_line_fast(const float* row, int V, int token, const LpAsk& a) {
    if (!a.allowed.empty()) return lp_line(row, V, token, a);
    if (row == nullptr || token < 0 || token >= V) return "LP nan";
    float mx = -INFINITY;
    for (int v = 0; v < V; ++v) mx = std::max(mx, row[v]);
    const float cut = mx - 30.0f;
    double se = 0.0;
    for (int v = 0; v < V; ++v)
        if (row[v] > cut) se += static_cast<double>(std::exp(row[v] - mx));   // (float exp, double sum: the same 6 decimals)
    const double lse = static_cast<double>(mx) + std::log(se);
    std::string out;
    char b[48];
    std::snprintf(b, sizeof b, "LP %.6f", static_cast<double>(row[token]) - lse);
    out += b;
    const int kk = std::min(std::max(a.k, 0), std::min(V, 20));
    if (kk > 0) {
        int top[20];
        int n = 0;
        for (int v = 0; v < V; ++v) {
            if (n == kk && !(row[v] > row[top[n - 1]])) continue;
            int i = n < kk ? n++ : n - 1;            // the last place (a full list drops its smallest)
            while (i > 0 && row[v] > row[top[i - 1]]) { top[i] = top[i - 1]; --i; }
            top[i] = v;
        }
        for (int j = 0; j < n; ++j) {
            std::snprintf(b, sizeof b, " %d:%.6f", top[j], static_cast<double>(row[top[j]]) - lse);
            out += b;
        }
    }
    return out;
}

}  // namespace strata::q4lite
