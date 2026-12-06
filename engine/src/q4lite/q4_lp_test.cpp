// q4_lp_test.cpp - Q4-LP (story-engine fork): lp_line_fast against lp_line on rows of Qwen4's vocabulary size.  No GPU, no model:
//   g++ -std=c++17 -O2 -I. q4_lp_test.cpp -o q4_lp_test && ./q4_lp_test
// The two must write the same line to 6 decimals (the log-sum-exp of the fast one leaves out the logits more than 30 below the largest) with the same K ids,
// and the fast one is timed beside the other (printed, not checked).
#include "q4_lp.hpp"

#include <chrono>
#include <cstdio>
#include <random>
#include <sstream>

using namespace strata::q4lite;

namespace {

int g_fail = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); ++g_fail; } } while (0)

struct Parsed { double lp = 0; std::vector<std::pair<int, double>> top; bool nan = false; };
Parsed parse(const std::string& line) {
    Parsed p;
    std::istringstream in(line);
    std::string w;
    in >> w;                                   // "LP"
    in >> w;
    if (w == "nan") { p.nan = true; return p; }
    p.lp = std::stod(w);
    while (in >> w) {
        const size_t c = w.find(':');
        p.top.emplace_back(std::stoi(w.substr(0, c)), std::stod(w.substr(c + 1)));
    }
    return p;
}

double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

}  // namespace

int main() {
    const int V = 248320;
    std::mt19937 rng(7);
    std::normal_distribution<float> base(0.0f, 3.0f);
    std::vector<float> row(static_cast<size_t>(V));
    double t_full = 0, t_fast = 0;
    int calls = 0;
    for (int trial = 0; trial < 12; ++trial) {
        for (float& x : row) x = base(rng);
        // a peaked row (a model that is sure), a flat one, and some between: a few ids lifted above the rest
        const float lift = trial % 3 == 0 ? 40.0f : (trial % 3 == 1 ? 0.0f : 12.0f);
        for (int j = 0; j < 8; ++j) row[static_cast<size_t>(rng() % V)] += lift - 2.0f * j;
        for (const int k : {0, 1, 10, 20}) {
            LpAsk a;
            a.k = k;
            const int token = static_cast<int>(rng() % V);
            double t0 = now();
            const std::string full = lp_line(row.data(), V, token, a);
            double t1 = now();
            const std::string fast = lp_line_fast(row.data(), V, token, a);
            double t2 = now();
            t_full += t1 - t0; t_fast += t2 - t1; ++calls;
            const Parsed pf = parse(full), pq = parse(fast);
            CHECK(!pf.nan && !pq.nan);
            CHECK(std::abs(pf.lp - pq.lp) <= 1.5e-6);
            CHECK(pf.top.size() == pq.top.size() && static_cast<int>(pq.top.size()) == k);
            for (size_t j = 0; j < pf.top.size() && j < pq.top.size(); ++j) {
                CHECK(pf.top[j].first == pq.top[j].first);
                CHECK(std::abs(pf.top[j].second - pq.top[j].second) <= 1.5e-6);
            }
            for (size_t j = 1; j < pq.top.size(); ++j) CHECK(pq.top[j - 1].second >= pq.top[j].second);
        }
    }
    {   // the edges: a token out of range, no row, K above 20, allowed= (lp_line's own)
        LpAsk a;
        a.k = 5;
        CHECK(lp_line_fast(row.data(), V, -1, a) == "LP nan" && lp_line_fast(row.data(), V, V, a) == "LP nan" && lp_line_fast(nullptr, V, 3, a) == "LP nan");
        a.k = 50;
        CHECK(parse(lp_line_fast(row.data(), V, 3, a)).top.size() == 20);
        a.k = 0;
        a.allowed = {5, 9, 3};
        CHECK(lp_line_fast(row.data(), V, 3, a) == lp_line(row.data(), V, 3, a));
    }
    {   // a short row with ties: the earlier id first, every id once
        std::vector<float> r = {1.0f, 3.0f, 3.0f, 2.0f, 3.0f};
        LpAsk a;
        a.k = 4;
        const Parsed p = parse(lp_line_fast(r.data(), 5, 0, a));
        CHECK(p.top.size() == 4 && p.top[0].first == 1 && p.top[1].first == 2 && p.top[2].first == 4 && p.top[3].first == 3);
    }
    std::printf("lp_line %.2f ms, lp_line_fast %.2f ms a call (V %d, %d calls)\n", 1000 * t_full / calls, 1000 * t_fast / calls, V, calls);
    std::printf(g_fail ? "%d check(s) failed\n" : "q4_lp_test: all checks passed\n", g_fail);
    return g_fail ? 1 : 0;
}
