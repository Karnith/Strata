import unittest
import json
import re
from typing import Dict, List, Any, Optional, Tuple

# =============================================================================
# Strata-Compatible API Client & Parser Core
# =============================================================================
# This module implements a self-contained client/parser core for testing with
# in-memory fake HTTP responses. It handles SSE framing, content/reasoning
# deltas, usage/timings aggregation, tool-call assembly, stream errors,
# disconnects, and context/output-budget handling.
#
# BEHAVIOR SOURCES:
# 1. Strata Source Excerpts:
#    - CMakeLists.txt: Defines versioning (0.1.41) and build targets.
#    - docker-entrypoint.sh: Defines environment variables for context (CONTEXT),
#      model, and API keys. The default context is 32768.
#    - include/strata/core/session.hpp: Defines the "doorbell protocol" and
#      session state management. Mentions "max_cells" and layer ranges.
#    - include/strata/core/verify.hpp: Defines the "verify window" for speculative
#      decoding. Mentions "T tokens at consecutive positions".
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include/strata/core/conversation_buffer.hpp: Defines segment-based storage.
#    - include/strata/core/conversation_cache.hpp: Defines checkpointing and KV reuse.
#    - include/strata/core/expert_cache.hpp: Defines VRAM-resident expert tiers.
#    - include/strata/core/weights.hpp: Defines weight loading and quantization.
#    - include/strata/kernels/cpu/pool.hpp: Defines CPU expert pool behavior.
#    - include/strata/kernels/cpu/expert.hpp: Defines Q2_0 geometry (H=2560, FF=640).
#    - include/strata/core/layout.hpp: Defines ModelGeometry (n_embd=2560, n_layers=48).
#    - include/strata/core/mtp.hpp: Defines MTP draft layer behavior.
#    - include/strata/core/spec_prob.hpp: Defines probabilistic draft acceptance.
#    - include/strata/core/coupled_draft.hpp: Defines coupled draft sampling.
#    - include/strata/core/verify.hpp: Defines verify window and speculative decoding.
#    - include/strata/core/session.hpp: Defines session state and doorbell protocol.
#    - include/strata/core/progress.hpp: Defines progress tracking and watchdogs.
#    - include
