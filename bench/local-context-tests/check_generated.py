"""Evaluate the generated client module in an isolated, offline test container."""
import ast
import json
import re
import runpy
import subprocess
import sys
from pathlib import Path


def main():
    path = Path(sys.argv[1])
    source = path.read_text(encoding="utf-8")
    result = {}
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        names = re.findall(r"^\s*def\s+(test_\w+)\s*\(", source, re.MULTILINE)
        print(json.dumps({"syntax_valid": False, "syntax_error": str(exc),
                          "literal_test_headers": len(names),
                          "unique_test_names": len(set(names)),
                          "execution_skipped": "Invalid Python; no tests or independent checks could run."}))
        return
    result["syntax_valid"] = True
    result["declared_test_methods"] = sum(isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
                                          for n in ast.walk(tree))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(n.name.split(".")[0] for n in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    result["imports"] = sorted(imports)
    result["standard_library_only"] = imports <= sys.stdlib_module_names
    try:
        own = subprocess.run([sys.executable, "-I", str(path), "-q"], capture_output=True, text=True, timeout=60)
        text = own.stdout + own.stderr
        found = re.search(r"Ran (\d+) tests?", text)
        result["generated_tests"] = {"returncode": own.returncode,
                                     "ran": int(found.group(1)) if found else None,
                                     "output_tail": text[-6000:]}
    except subprocess.TimeoutExpired:
        result["generated_tests"] = {"timeout_s": 60}
    checks = []

    def check(label, fn):
        try:
            fn()
            checks.append({"name": label, "passed": True})
        except BaseException as exc:
            checks.append({"name": label, "passed": False, "error": f"{type(exc).__name__}: {exc}"})

    try:
        module = runpy.run_path(str(path), run_name="generated_contract_module")
    except BaseException as exc:
        result["import_error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(result))
        return

    def equal(actual, expected):
        assert actual == expected, f"expected {expected!r}, got {actual!r}"

    def rejects(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError("expected ValueError")

    fit = module.get("fit_output")
    parse = module.get("parse_sse")
    auth = module.get("auth_headers")
    result["required_functions"] = {name: callable(module.get(name)) for name in
                                    ("fit_output", "parse_sse", "auth_headers")}
    for ctx in (64, 32768, 131072):
        for prompt in (0, ctx // 2, ctx - 9):
            room = ctx - prompt - 8
            for maximum in (None, 0, -1):
                check(f"budget_unlimited_{ctx}_{prompt}_{maximum}",
                      lambda ctx=ctx, prompt=prompt, maximum=maximum, room=room:
                      equal(fit(prompt, maximum, ctx), room))
            check(f"budget_exact_{ctx}_{prompt}",
                  lambda ctx=ctx, prompt=prompt, room=room: equal(fit(prompt, room, ctx), room))
            check(f"budget_reject_{ctx}_{prompt}",
                  lambda ctx=ctx, prompt=prompt, room=room: rejects(lambda: fit(prompt, room + 1, ctx)))
            check(f"budget_fit_{ctx}_{prompt}",
                  lambda ctx=ctx, prompt=prompt, room=room: equal(fit(prompt, room + 1, ctx, fit=True), room))
        for maximum in (None, 0, -1, 1, 64000):
            for clamp in (False, True):
                check(f"budget_no_room_{ctx}_{maximum}_{clamp}",
                      lambda ctx=ctx, maximum=maximum, clamp=clamp:
                      rejects(lambda: fit(ctx - 8, maximum, ctx, fit=clamp)))
    check("original_32k_request_rejected", lambda: rejects(lambda: fit(25210, 64000, 32768)))
    check("original_128k_request_fits", lambda: equal(fit(25210, 64000, 131072), 64000))
    check("negative_prompt", lambda: rejects(lambda: fit(-1, 10, 32768)))
    check("zero_context", lambda: rejects(lambda: fit(0, 10, 0)))

    frames = [
        {"choices": [{"delta": {"reasoning_content": "Think €"}}]},
        {"choices": [{"delta": {"content": "Hello "}}]},
        {"choices": [{"delta": {"content": "世界🙂"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 100, "completion_tokens": 9,
                   "prompt_tokens_details": {"cached_tokens": 80}},
         "timings": {"prompt_ms": 50, "predicted_ms": 100}},
    ]

    def wire(items, done=True):
        data = b": keep-alive\n\n" + b"".join(
            b"data: " + json.dumps(item, ensure_ascii=False).encode() + b"\n\n" for item in items)
        return data + (b"data: [DONE]\n\n" if done else b"")

    data = wire(frames)
    for size in (1, 2, 3, 7, 31, len(data)):
        def verify(size=size):
            got = parse(data[i:i + size] for i in range(0, len(data), size))
            equal(got["content"], "Hello 世界🙂")
            equal(got["reasoning"], "Think €")
            equal(got["finish_reason"], "stop")
            equal(got["usage"], frames[-1]["usage"])
            equal(got["timings"], frames[-1]["timings"])
        check(f"sse_utf8_fragment_size_{size}", verify)

    calls = [
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                                 "function": {"name": "look", "arguments": '{"a":'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "up", "arguments": "1}"}}]},
                      "finish_reason": "tool_calls"}]},
    ]

    def verify_tool():
        got = parse([wire(calls)])
        equal(got["tool_calls"], [{"id": "c1", "type": "function",
                                  "function": {"name": "lookup", "arguments": '{"a":1}'}}])
        equal(got["finish_reason"], "tool_calls")
    check("sse_tool_fragments", verify_tool)
    check("sse_missing_done", lambda: rejects(lambda: parse([wire(frames, done=False)])))
    check("sse_bad_json", lambda: rejects(lambda: parse([b"data: {invalid}\n\ndata: [DONE]\n\n"])))
    check("sse_error_object", lambda: rejects(lambda: parse([wire([{"error": {"message": "failed"}}])])) )
    check("auth_none", lambda: equal(auth(None).get("Authorization"), None))
    check("auth_empty", lambda: equal(auth("").get("Authorization"), None))
    check("auth_key", lambda: equal(auth("contract-test-key").get("Authorization"), "Bearer contract-test-key"))
    result["independent_checks"] = {"passed": sum(c["passed"] for c in checks), "total": len(checks),
                                     "failures": [c for c in checks if not c["passed"]]}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
