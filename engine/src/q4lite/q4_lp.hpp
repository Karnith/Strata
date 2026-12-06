// src/q4lite/q4_lp.hpp - LP lines (story-engine fork, docs/STORY_ENGINE_PLAN.md phase 3): `logprobs=K` / `allowed=a,b,c` on a GEN / BGEN line.
//
// After the `T <id>` of a token made from the logits on the host, one line in the Strata engine's format (engine/src/program/generate.cpp emit_lp_line), so the
// server's one reader (serve/server_parts/openai_api.py LogprobEntries) serves this engine too:
//   LP <logprob of the token> [<id>:<logprob> ...]
// from the token's logits before penalties, temperature and the sampling cuts.  The ids: those of allowed= (the token itself left out; the server renormalises
// over them), else the K most likely (0..20; the token can be one of them).  "LP nan" when the row is missing or the token is out of range.
// Which tokens get one: the first token of every request (the prompt's logits: the single request and every slot's admission) and each later token of the
// single request (its decode runs one token at a time when logprobs are asked: MTP windows keep no logits on the host).  A slot's `BT` tokens get none (as with
// the Strata engine: the server asks a slot for logprobs only with max_tokens 1).  A request without logprobs= never reaches this file.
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

}  // namespace strata::q4lite
