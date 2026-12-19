"""Measure fresh-prompt and reused-prefix speed through a running Strata API.

Run with the container's Python environment and --config pointing to its model
config. Authentication is read from that file and never written to the report.
The context limit and model settings are left as they are. The default workload
is synthetic Python code with thinking off. --source-root uses real source, and
--task-file and --reasoning-effort select the coding task and thinking level.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path


def length(value: str) -> int:
    value = value.strip().lower()
    return int(value[:-1]) * 1024 if value.endswith("k") else int(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--lengths", default="4k,16k,32k,64k,96k,124k")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--skip-cache-probe", action="store_true")
    parser.add_argument("--source-root", type=Path, help="Use mixed real source files instead of synthetic Python.")
    parser.add_argument("--task-file", type=Path, help="Instructions for the final user turn.")
    parser.add_argument("--expected-json", type=Path, help="Check these exact key/value pairs in the answer JSON.")
    parser.add_argument("--reasoning-effort", choices=("none", "low", "medium", "high"), default="none")
    parser.add_argument("--out", type=Path, default=Path("context-speed.json"))
    a = parser.parse_args()
    targets = [length(v) for v in a.lengths.split(",")]
    if a.runs < 1 or a.max_tokens < 1 or not targets or min(targets) < 512:
        parser.error("Use positive runs/output cap and prompt lengths of at least 512 tokens.")

    cfg = json.loads(a.config.read_text(encoding="utf-8"))
    root = Path(cfg["cwd"])
    sys.path[:0] = [str(root), str(root / "tools")]
    from strata_tokenizer import Tokenizer
    from serve.frontend import ChatTemplate, openai_to_messages

    directory = Path(cfg["tokenizer"])
    vocab = json.loads((directory / "vocab.json").read_text(encoding="utf-8"))
    tokens = [None] * len(vocab)
    for token, number in vocab.items():
        tokens[number] = token
    tok = Tokenizer(tokens, (directory / "merges.txt").read_text(encoding="utf-8").splitlines(),
                    json.loads((directory / "token_type.json").read_text(encoding="utf-8")))
    template = ChatTemplate(directory / "chat_template.jinja")
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        key = cfg["api_key"][0] if isinstance(cfg["api_key"], list) else cfg["api_key"]
        headers["Authorization"] = "Bearer " + key
    base = a.url.rstrip("/")

    def get(path):
        req = urllib.request.Request(base + path, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)

    initial = get("/v1/status")
    context = int(initial["context"]["max_positions"])
    if max(targets) + a.max_tokens + 128 > context:
        parser.error(f"Prompt plus output cap must fit the active {context}-token context (with header margin).")
    if initial.get("concurrency", {}).get("serving", 1) != 1:
        parser.error("This serial test expects one serving slot.")
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "workload": "synthetic Python code; warmed expert cache; changing early nonce for fresh prompts",
        "model": initial.get("model"), "engine": initial.get("engine"),
        "context": context, "engine_args": cfg["args"],
        "temperature": 0, "reasoning_effort": a.reasoning_effort, "output_cap": a.max_tokens,
        "runs_per_length": a.runs, "initial_machine_snapshot": initial.get("machine"),
        "rows": [], "summary": {},
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    task = (a.task_file.read_text(encoding="utf-8") if a.task_file else
            "Review the module above in at least 1,000 words. Explain correctness, integer arithmetic, "
            "edge cases, testing, complexity, and maintainability. Keep writing until done.")
    expected_json = json.loads(a.expected_json.read_text(encoding="utf-8")) if a.expected_json else None
    report["task"] = task
    report["expected_json"] = expected_json

    def save():
        temp = a.out.with_name(a.out.name + ".tmp")
        temp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        temp.replace(a.out)

    def request(content, maximum=None, reasoning_effort=None):
        # A second turn leaves a checkpoint after the code. Repeating this
        # request can reuse it even at lengths below the periodic checkpoint.
        return {"model": initial["model"], "messages": [
            {"role": "user", "content": content},
            {"role": "user", "content": task}],
            "temperature": 0, "reasoning_effort": reasoning_effort or a.reasoning_effort,
            "max_tokens": maximum or a.max_tokens,
            "stream": True, "stream_options": {"include_usage": True}}

    def count(req):
        messages, tools, kwargs = openai_to_messages(req)
        return len(tok.encode(template.render(messages, tools, **kwargs), parse_special=True))

    def perform(mode, req, target=None, trial=None, nonce=None, filler_chars=None):
        before = get("/v1/status")
        if before.get("activity", {}).get("in_flight", 0):
            raise RuntimeError("Strata is serving another request. Run the benchmark when other clients are idle.")
        body = json.dumps(req).encode("utf-8")
        print(f"start {mode}: target={target}, trial={trial}", flush=True)
        started = time.perf_counter()
        first, first_answer, usage, timings, finish, completed = None, None, None, None, None, False
        texts, answers, reasons, samples = [], [], [], []
        chars, sample_step, sample_last, last_progress = 0, 512, 0, started
        wire = urllib.request.Request(base + "/v1/chat/completions", data=body, headers=headers)
        with urllib.request.urlopen(wire, timeout=1800) as response:
            for line in response:
                if not line.startswith(b"data: "):
                    continue
                payload = line[6:].strip()
                if payload == b"[DONE]":
                    completed = True
                    break
                chunk = json.loads(payload)
                if chunk.get("error"):
                    raise RuntimeError(str(chunk["error"]))
                usage = chunk.get("usage") or usage
                timings = chunk.get("timings") or timings
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta", {})
                    text = (delta.get("reasoning_content") or "") + (delta.get("content") or "")
                    if text:
                        if first is None:
                            first = time.perf_counter() - started
                        texts.append(text)
                        answers.append(delta.get("content") or "")
                        if delta.get("content") and first_answer is None:
                            first_answer = time.perf_counter() - started
                        reasons.append(delta.get("reasoning_content") or "")
                        chars += len(text)
                        if chars - sample_last >= sample_step:
                            samples.append((chars, time.perf_counter() - started))
                            sample_last = chars
                            if len(samples) > 128:
                                samples = samples[::2]
                                sample_step *= 2
                        if time.perf_counter() - last_progress >= 15:
                            print(f"progress {mode}: {time.perf_counter() - started:.0f}s, "
                                  f"{chars:,} streamed characters", flush=True)
                            last_progress = time.perf_counter()
                    finish = choice.get("finish_reason") or finish
        elapsed = time.perf_counter() - started
        if not completed or not usage or not timings or first is None:
            raise RuntimeError("Incomplete response or missing engine timings; no speed estimate will be invented.")
        cached = int(usage.get("prompt_tokens_details", {}).get("cached_tokens", 0))
        if mode == "fresh" and cached > 128:
            raise RuntimeError(f"Fresh prompt reused {cached} tokens; this sample is not a fresh-prefill measurement.")
        row = {"mode": mode, "target": target, "trial": trial, "nonce": nonce,
               "reasoning_effort": req["reasoning_effort"],
               "filler_chars": filler_chars, "request_sha256": hashlib.sha256(body).hexdigest(),
               "prompt_tokens": usage["prompt_tokens"], "cached_tokens": cached,
               "generated_tokens": usage["completion_tokens"], "finish_reason": finish,
               "client_first_token_s": round(first, 3), "client_total_s": round(elapsed, 3),
               "timings": timings, "output": "".join(texts)}
        row["client_first_answer_s"] = round(first_answer, 3) if first_answer is not None else None
        row["answer"] = "".join(answers)
        row["reasoning"] = "".join(reasons)
        samples.append((chars, time.perf_counter() - started))
        points = [(len(tok.encode(row["output"][:n])), seconds) for n, seconds in samples]
        windows, start_n, start_s, cursor = [], 0, first, 0
        for boundary in (512, 1024, 2048, 4096, 8192, 16384, 32768, 64000):
            while cursor < len(points) and points[cursor][0] < boundary:
                cursor += 1
            if cursor >= len(points):
                break
            end_n, end_s = points[cursor]
            if end_n > start_n and end_s > start_s:
                windows.append({"from_text_tokens": start_n, "to_text_tokens": end_n,
                                "active_context_estimate": row["prompt_tokens"] + end_n,
                                "seconds": round(end_s - start_s, 3),
                                "tok_s_estimate": round((end_n - start_n) / (end_s - start_s), 1)})
                start_n, start_s = end_n, end_s
        if points and points[-1][0] - start_n >= 256 and points[-1][1] > start_s:
            end_n, end_s = points[-1]
            windows.append({"from_text_tokens": start_n, "to_text_tokens": end_n,
                            "active_context_estimate": row["prompt_tokens"] + end_n,
                            "seconds": round(end_s - start_s, 3),
                            "tok_s_estimate": round((end_n - start_n) / (end_s - start_s), 1)})
        row["stream_windows"] = {"method": "Approximate: tokenized streamed text and SSE arrival times; "
                                 "control tokens omitted, chunks may contain multiple tokens.", "windows": windows}
        if expected_json is not None and mode != "warmup":
            answer = row["answer"].strip()
            try:
                found = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
                row["quality_check"] = {"passed": all(found.get(k) == v for k, v in expected_json.items()),
                                        "expected": expected_json, "actual": found}
            except (ValueError, AttributeError):
                row["quality_check"] = {"passed": False, "expected": expected_json, "actual": None}
        after = get("/v1/status")
        row["after_request_machine_snapshot"] = after.get("machine")
        history = get("/metrics").get("requests", [])
        if history and history[0].get("prompt_tokens") == row["prompt_tokens"]:
            row["engine_extra"] = {k: history[0].get(k) for k in
                                   ("hit_rate", "pcie_share", "ram_blobs", "drafts_offered", "drafts_accepted")}
        report["rows"].append(row)
        save()
        print(f"done {mode}: prompt={row['prompt_tokens']}, cached={cached}, "
              f"output={row['generated_tokens']}, prefill={timings.get('prompt_per_second')} tok/s, "
              f"decode={timings.get('predicted_per_second')} tok/s, first={first:.2f}s", flush=True)

    save()
    try:
        # This short request warms the engine; it does not measure reasoning.
        perform("warmup", request("def ready(): return True", 32, reasoning_effort="none"))
        anchors = None
        if a.source_root:
            source_root = a.source_root.resolve()
            candidates = []
            for name in ("serve", "src", "include", "tools"):
                candidates.extend(p for p in (source_root / name).rglob("*")
                                  if p.is_file() and p.suffix in (".py", ".cpp", ".cu", ".hpp", ".h"))
            candidates.extend(source_root / name for name in ("setup.py", "docker-entrypoint.sh", "CMakeLists.txt"))
            candidates = sorted(set(p for p in candidates if p.exists()))
            manifest, chunks = [], []
            for path in candidates:
                raw = path.read_bytes()
                text = raw.decode("utf-8", errors="replace")
                relative = path.relative_to(source_root).as_posix()
                manifest.append({"path": relative, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
                chunks.append([f"\n--- {relative} (characters {i}:{i + 4096}) ---\n{text[i:i + 4096]}\n"
                               for i in range(0, len(text), 4096)])
            # Round-robin chunks mix files/languages rather than letting one large
            # source file fill every context length.
            filler = "".join(parts[i] for i in range(max(map(len, chunks))) for parts in chunks if i < len(parts))
            report["workload"] = "Mixed real repository source; round-robin file excerpts; fresh early nonce"
            report["source_manifest"] = manifest
            if expected_json:
                specs = [("serve/server.py", r"(?m)^CTX_SLACK\s*=\s*8"),
                         ("src/program/generate.cpp" if (source_root / "src/program/generate.cpp").exists()
                          else "src/generate.cpp", r"int prompt_cache = 6;"),
                         ("docker-entrypoint.sh", r'CONTEXT="\$\{CONTEXT:-32768\}"')]
                anchors = []
                for name, pattern in specs:
                    text = (source_root / name).read_text(encoding="utf-8")
                    match = re.search(pattern, text)
                    if not match:
                        raise RuntimeError(f"Quality-check source assertion failed for {name}.")
                    lo = text.rfind("\n", 0, max(0, match.start() - 180)) + 1
                    hi = text.find("\n", match.end() + 180)
                    anchors.append(f"\n--- source excerpt: {name} ---\n{text[lo:hi if hi >= 0 else len(text)]}\n")
        else:
            filler = "\n".join(f"def task_{i:05d}(value: int) -> int: return "
                               f"(value * {(i % 97) + 1} + {i}) % 100003" for i in range(16000))
        for target in targets:
            for trial in range(1, a.runs + 1):
                nonce = uuid.uuid4().hex
                prefix = f"{nonce}\nRepository source excerpts follow:\n" if a.source_root else \
                         f"{nonce}\nReview this synthetic Python module:\n"
                def content(n):
                    if anchors:
                        half = n // 2
                        return prefix + anchors[0] + filler[:half] + anchors[1] + filler[half:n] + anchors[2]
                    return prefix + filler[:n]
                lo, hi = 0, len(filler)
                if count(request(content(len(filler)))) < target:
                    raise RuntimeError(f"Not enough filler to construct {target} prompt tokens.")
                while lo < hi:
                    middle = (lo + hi + 1) // 2
                    if count(request(content(middle))) <= target:
                        lo = middle
                    else:
                        hi = middle - 1
                req = request(content(lo))
                expected = count(req)
                if not target - 32 <= expected <= target:
                    raise RuntimeError(f"Could not construct target {target}: got {expected}.")
                perform("fresh", req, target, trial, nonce, lo)
                if trial == 1 and not a.skip_cache_probe:
                    perform("repeated", req, target, trial, nonce, lo)
        for target in targets:
            rows = [r for r in report["rows"] if r["mode"] == "fresh" and r["target"] == target]
            summary = {}
            for label, values in {
                "prefill_tok_s": [r["timings"].get("prompt_per_second") for r in rows],
                "decode_tok_s": [r["timings"].get("predicted_per_second") for r in rows],
                "first_token_s": [r["client_first_token_s"] for r in rows],
                "total_s": [r["client_total_s"] for r in rows],
                "generated_tokens": [r["generated_tokens"] for r in rows],
            }.items():
                if all(v is not None for v in values):
                    summary[label] = {"median": statistics.median(values), "min": min(values), "max": max(values)}
            report["summary"][str(target)] = summary
        print("Fresh-prompt medians:", flush=True)
        for target, summary in report["summary"].items():
            print(target, json.dumps(summary), flush=True)
    except BaseException as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        save()


if __name__ == "__main__":
    main()
