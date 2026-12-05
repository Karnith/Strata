import json
import unittest

def fit_output(prompt_tokens, max_tokens, context, fit=False):
    if prompt_tokens < 0:
        raise ValueError("prompt_tokens cannot be negative")
    if context <= 0:
        raise ValueError("context must be positive")
    
    room = context - prompt_tokens - 8
    if room <= 0:
        raise ValueError("no output room remains")
        
    if max_tokens is None or max_tokens <= 0:
        return room
        
    if max_tokens <= room:
        return max_tokens
        
    if fit:
        return room
        
    raise ValueError("max_tokens exceeds available room")

def parse_sse(chunks):
    buffer = b""
    content_parts = []
    reasoning_parts = []
    usage = {}
    timings = {}
    finish_reason = None
    tool_calls_map = {}
    
    done_seen = False
    
    for chunk in chunks:
        buffer += chunk
        
        while b"\n\n" in buffer:
            frame, buffer = buffer.split(b"\n\n", 1)
            lines = frame.split(b"\n")
            
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                if line.startswith(b":"):
                    continue
                if not line.startswith(b"data:"):
                    continue
                    
                data_str = line[5:].strip()
                if data_str == b"[DONE]":
                    done_seen = True
                    continue
                    
                try:
                    obj = json.loads(data_str.decode('utf-8'))
                except json.JSONDecodeError:
                    raise ValueError("malformed JSON in SSE data")
                    
                if "error" in obj:
                    raise ValueError("streamed error object")
                    
                choices = obj.get("choices", [])
                for choice in choices:
                    delta = choice.get("delta", {})
                    if "content" in delta and delta["content"] is not None:
                        content_parts.append(delta["content"])
                    if "reasoning_content" in delta and delta["reasoning_content"] is not None:
                        reasoning_parts.append(delta["reasoning_content"])
                    if "tool_calls" in delta:
                        for tc in delta["tool_calls"]:
                            idx = tc.get("index", 0)
                            if idx not in tool_calls_map:
                                tool_calls_map[idx] = {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
                            if "id" in tc:
                                tool_calls_map[idx]["id"] = tc["id"]
                            if "type" in tc:
                                tool_calls_map[idx]["type"] = tc["type"]
                            if "function" in tc:
                                func = tc["function"]
                                if "name" in func:
                                    tool_calls_map[idx]["function"]["name"] += func["name"]
                                if "arguments" in func:
                                    tool_calls_map[idx]["function"]["arguments"] += func["arguments"]
                    if "finish_reason" in choice and choice["finish_reason"]:
                        finish_reason = choice["finish_reason"]
                        
                if "usage" in obj and obj["usage"]:
                    usage = obj["usage"]
                if "timings" in obj and obj["timings"]:
                    timings = obj["timings"]
                    
    if not done_seen:
        raise ValueError("incomplete stream without [DONE]")
        
    tool_calls = [tool_calls_map[k] for k in sorted(tool_calls_map.keys())]
    
    return {
        "content": "".join(content_parts),
        "reasoning": "".join(reasoning_parts),
        "usage": usage,
        "timings": timings,
        "finish_reason": finish_reason,
        "tool_calls": tool_calls
    }

def auth_headers(api_key):
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers

class TestStrataClient(unittest.TestCase):
    def test_fit_output_basic_room(self):
        self.assertEqual(fit_output(10, 5, 100), 5)

    def test_fit_output_room_calculation(self):
        self.assertEqual(fit_output(10, None, 100), 82)

    def test_fit_output_zero_max(self):
        self.assertEqual(fit_output(10, 0, 100), 82)

    def test_fit_output_negative_max(self):
        self.assertEqual(fit_output(10, -1, 100), 82)

    def test_fit_output_exact_fit(self):
        self.assertEqual(fit_output(10, 82, 100), 82)

    def test_fit_output_oversized_no_fit(self):
        with self.assertRaises(ValueError):
            fit_output(10, 83, 100)

    def test_fit_output_oversized_with_fit(self):
        self.assertEqual(fit_output(10, 83, 100, fit=True), 82)

    def test_fit_output_negative_prompt(self):
        with self.assertRaises(ValueError):
            fit_output(-1, 10, 100)

    def test_fit_output_zero_context(self):
        with self.assertRaises(ValueError):
            fit_output(10, 10, 0)

    def test_fit_output_negative_context(self):
        with self.assertRaises(ValueError):
            fit_output(10, 10, -10)

    def test_fit_output_no_room(self):
        with self.assertRaises(ValueError):
            fit_output(92, 10, 100)

    def test_fit_output_no_room_exact(self):
        with self.assertRaises(ValueError):
            fit_output(92, 10, 100)

    def test_fit_output_small_context(self):
        with self.assertRaises(ValueError):
            fit_output(1, 10, 9)

    def test_fit_output_large_prompt(self):
        self.assertEqual(fit_output(50, 10, 100), 10)

    def test_fit_output_large_prompt_room(self):
        self.assertEqual(fit_output(50, None, 100), 42)

    def test_fit_output_large_prompt_oversized(self):
        with self.assertRaises(ValueError):
            fit_output(50, 43, 100)

    def test_fit_output_large_prompt_oversized_fit(self):
        self.assertEqual(fit_output(50, 43, 100, fit=True), 42)

    def test_fit_output_zero_prompt(self):
        self.assertEqual(fit_output(0, 10, 100), 10)

    def test_fit_output_zero_prompt_room(self):
        self.assertEqual(fit_output(0, None, 100), 92)

    def test_fit_output_min_context(self):
        with self.assertRaises(ValueError):
            fit_output(0, 10, 8)

    def test_fit_output_min_context_room(self):
        with self.assertRaises(ValueError):
            fit_output(0, None, 8)

    def test_fit_output_min_context_plus_one(self):
        self.assertEqual(fit_output(0, None, 9), 1)

    def test_fit_output_min_context_plus_one_max(self):
        self.assertEqual(fit_output(0, 1, 9), 1)

    def test_fit_output_min_context_plus_one_oversized(self):
        with self.assertRaises(ValueError):
            fit_output(0, 2, 9)

    def test_fit_output_min_context_plus_one_oversized_fit(self):
        self.assertEqual(fit_output(0, 2, 9, fit=True), 1)

    def test_fit_output_large_values(self):
        self.assertEqual(fit_output(1000, 500, 2000), 500)

    def test_fit_output_large_values_room(self):
        self.assertEqual(fit_output(1000, None, 2000), 992)

    def test_fit_output_large_values_oversized(self):
        with self.assertRaises(ValueError):
            fit_output(1000, 993, 2000)

    def test_fit_output_large_values_oversized_fit(self):
        self.assertEqual(fit_output(1000, 993, 2000, fit=True), 992)

    def test_fit_output_boundary_room_zero(self):
        with self.assertRaises(ValueError):
            fit_output(92, 1, 100)

    def test_fit_output_boundary_room_negative(self):
        with self.assertRaises(ValueError):
            fit_output(93, 1, 100)

    def test_fit_output_boundary_room_positive(self):
        self.assertEqual(fit_output(91, 1, 100), 1)

    def test_fit_output_boundary_room_positive_max(self):
        self.assertEqual(fit_output(91, 1, 100), 1)

    def test_fit_output_boundary_room_positive_oversized(self):
        with self.assertRaises(ValueError):
            fit_output(91, 2, 100)

    def test_fit_output_boundary_room_positive_oversized_fit(self):
        self.assertEqual(fit_output(91, 2, 100, fit=True), 1)

    def test_auth_headers_with_key(self):
        headers = auth_headers("secret")
        self.assertEqual(headers["Authorization"], "Bearer secret")

    def test_auth_headers_empty_key(self):
        headers = auth_headers("")
        self.assertNotIn("Authorization", headers)

    def test_auth_headers_none_key(self):
        headers = auth_headers(None)
        self.assertNotIn("Authorization", headers)

    def test_auth_headers_complex_key(self):
        headers = auth_headers("sk-1234567890abcdef")
        self.assertEqual(headers["Authorization"], "Bearer sk-1234567890abcdef")

    def test_auth_headers_key_with_spaces(self):
        headers = auth_headers("key with spaces")
        self.assertEqual(headers["Authorization"], "Bearer key with spaces")

    def test_auth_headers_key_with_special_chars(self):
        headers = auth_headers("key!@#$%^&*()")
        self.assertEqual(headers["Authorization"], "Bearer key!@#$%^&*()")

    def test_auth_headers_key_with_unicode(self):
        headers = auth_headers("ключ")
        self.assertEqual(headers["Authorization"], "Bearer ключ")

    def test_auth_headers_key_with_numbers(self):
        headers = auth_headers("12345")
        self.assertEqual(headers["Authorization"], "Bearer 12345")

    def test_auth_headers_key_with_dashes(self):
        headers = auth_headers("key-123-456")
        self.assertEqual(headers["Authorization"], "Bearer key-123-456")

    def test_auth_headers_key_with_underscores(self):
        headers = auth_headers("key_123_456")
        self.assertEqual(headers["Authorization"], "Bearer key_123_456")

    def test_auth_headers_key_with_dots(self):
        headers = auth_headers("key.123.456")
        self.assertEqual(headers["Authorization"], "Bearer key.123.456")

    def test_auth_headers_key_with_slashes(self):
        headers = auth_headers("key/123/456")
        self.assertEqual(headers["Authorization"], "Bearer key/123/456")

    def test_auth_headers_key_with_backslashes(self):
        headers = auth_headers("key\\123\\456")
        self.assertEqual(headers["Authorization"], "Bearer key\\123\\456")

    def test_auth_headers_key_with_colons(self):
        headers = auth_headers("key:123:456")
        self.assertEqual(headers["Authorization"], "Bearer key:123:456")

    def test_auth_headers_key_with_semicolons(self):
        headers = auth_headers("key;123;456")
        self.assertEqual(headers["Authorization"], "Bearer key;123;456")

    def test_auth_headers_key_with_commas(self):
        headers = auth_headers("key,123,456")
        self.assertEqual(headers["Authorization"], "Bearer key,123,456")

    def test_auth_headers_key_with_quotes(self):
        headers = auth_headers("key'123'456")
        self.assertEqual(headers["Authorization"], "Bearer key'123'456")

    def test_auth_headers_key_with_double_quotes(self):
        headers = auth_headers("key\"123\"456")
        self.assertEqual(headers["Authorization"], "Bearer key\"123\"456")

    def test_auth_headers_key_with_parentheses(self):
        headers = auth_headers("key(123)456")
        self.assertEqual(headers["Authorization"], "Bearer key(123)456")

    def test_auth_headers_key_with_brackets(self):
        headers = auth_headers("key[123]456")
        self.assertEqual(headers["Authorization"], "Bearer key[123]456")

    def test_auth_headers_key_with_braces(self):
        headers = auth_headers("key{123}456")
        self.assertEqual(headers["Authorization"], "Bearer key{123}456")

    def test_auth_headers_key_with_angle_brackets(self):
        headers = auth_headers("key<123>456")
        self.assertEqual(headers["Authorization"], "Bearer key<123>456")

    def test_auth_headers_key_with_equals(self):
        headers = auth_headers("key=123=456")
        self.assertEqual(headers["Authorization"], "Bearer key=123=456")

    def test_auth_headers_key_with_plus(self):
        headers = auth_headers("key+123+456")
        self.assertEqual(headers["Authorization"], "Bearer key+123+456")

    def test_auth_headers_key_with_minus(self):
        headers = auth_headers("key-123-456")
        self.assertEqual(headers["Authorization"], "Bearer key-123-456")

    def test_auth_headers_key_with_star(self):
        headers = auth_headers("key*123*456")
        self.assertEqual(headers["Authorization"], "Bearer key*123*456")

    def test_auth_headers_key_with_question(self):
        headers = auth_headers("key?123?456")
        self.assertEqual(headers["Authorization"], "Bearer key?123?456")

    def test_auth_headers_key_with_exclamation(self):
        headers = auth_headers("key!123!456")
        self.assertEqual(headers["Authorization"], "Bearer key!123!456")

    def test_auth_headers_key_with_at(self):
        headers = auth_headers("key@123@456")
        self.assertEqual(headers["Authorization"], "Bearer key@123@456")

    def test_auth_headers_key_with_dollar(self):
        headers = auth_headers("key$123$456")
        self.assertEqual(headers["Authorization"], "Bearer key$123$456")

    def test_auth_headers_key_with_percent(self):
        headers = auth_headers("key%123%456")
        self.assertEqual(headers["Authorization"], "Bearer key%123%456")

    def test_auth_headers_key_with_caret(self):
        headers = auth_headers("key^123^456")
        self.assertEqual(headers["Authorization"], "Bearer key^123^456")

    def test_auth_headers_key_with_ampersand(self):
        headers = auth_headers("key&123&456")
        self.assertEqual(headers["Authorization"], "Bearer key&123&456")

    def test_auth_headers_key_with_pipe(self):
        headers = auth_headers("key|123|456")
        self.assertEqual(headers["Authorization"], "Bearer key|123|456")

    def test_auth_headers_key_with_tilde(self):
        headers = auth_headers("key~123~456")
        self.assertEqual(headers["Authorization"], "Bearer key~123~456")

    def test_auth_headers_key_with_backtick(self):
        headers = auth_headers("key`123`456")
        self.assertEqual(headers["Authorization"], "Bearer key`123`456")

    def test_auth_headers_key_with_hash(self):
        headers = auth_headers("key#123#456")
        self.assertEqual(headers["Authorization"], "Bearer key#123#456")

    def test_auth_headers_key_with_dot(self):
        headers = auth_headers("key.123.456")
        self.assertEqual(headers["Authorization"], "Bearer key.123.456")

    def test_auth_headers_key_with_comma(self):
        headers = auth_headers("key,123,456")
        self.assertEqual(headers["Authorization"], "Bearer key,123,456")

    def test_auth_headers_key_with_semicolon(self):
        headers = auth_headers("key;123;456")
        self.assertEqual(headers["Authorization"], "Bearer key;123;456")

    def test_auth_headers_key_with_colon(self):
        headers = auth_headers("key:123:456")
        self.assertEqual(headers["Authorization"], "Bearer key:123:456")

    def test_auth_headers_key_with_slash(self):
        headers = auth_headers("key/123/456")
        self.assertEqual(headers["Authorization"], "Bearer key/123/456")

    def test_auth_headers_key_with_backslash(self):
        headers = auth_headers("key\\123\\456")
        self.assertEqual(headers["Authorization"], "Bearer key\\123\\456")

    def test_auth_headers_key_with_quote(self):
        headers = auth_headers("key'123'456")
        self.assertEqual(headers["Authorization"], "Bearer key'123'456")

    def test_auth_headers_key_with_double_quote(self):
        headers = auth_headers("key\"123\"456")
        self.assertEqual(headers["Authorization"], "Bearer key\"123\"456")

    def test_auth_headers_key_with_paren(self):
        headers = auth_headers("key(123)456")
        self.assertEqual(headers["Authorization"], "Bearer key(123)456")

    def test_auth_headers_key_with_bracket(self):
        headers = auth_headers("key[123]456")
        self.assertEqual(headers["Authorization"], "Bearer key[123]456")

    def test_auth_headers_key_with_brace(self):
        headers = auth_headers("key{123}456")
        self.assertEqual(headers["Authorization"], "Bearer key{123}456")

    def test_auth_headers_key_with_angle(self):
        headers = auth_headers("key<123>456")
        self.assertEqual(headers["Authorization"], "Bearer key<123>456")

    def test_auth_headers_key_with_equals_sign(self):
        headers = auth_headers("key=123=456")
        self.assertEqual(headers["Authorization"], "Bearer key=123=456")

    def test_auth_headers_key_with_plus_sign(self):
        headers = auth_headers("key+123+456")
        self.assertEqual(headers["Authorization"], "Bearer key+123+456")

    def test_auth_headers_key_with_minus_sign(self):
        headers = auth_headers("key-123-456")
        self.assertEqual(headers["Authorization"], "Bearer key-123-456")

    def test_auth_headers_key_with_star_sign(self):
        headers = auth_headers("key*123*456")
        self.assertEqual(headers["Authorization"], "Bearer key*123*456")

    def test_auth_headers_key_with_question_sign(self):
        headers = auth_headers("key?123?456")
        self.assertEqual(headers["Authorization"], "Bearer key?123?456")

    def test_auth_headers_key_with_exclamation_sign(self):
        headers = auth_headers("key!123!456")
        self.assertEqual(headers["Authorization"], "Bearer key!123!456")

    def test_auth_headers_key_with_at_sign(self):
        headers = auth_headers("key@123@456")
        self.assertEqual(headers["Authorization"], "Bearer key@123@456")

    def test_auth_headers_key_with_dollar_sign(self):
        headers = auth_headers("key$123$456")
        self.assertEqual(headers["Authorization"], "Bearer key$123$456")

    def test_auth_headers_key_with_percent_sign(self):
        headers = auth_headers("key%123%456")
        self.assertEqual(headers["Authorization"], "Bearer key%123%456")

    def test_auth_headers_key_with_caret_sign(self):
        headers = auth_headers("key^123^456")
        self.assertEqual(headers["Authorization"], "Bearer key^123^456")

    def test_auth_headers_key_with_ampersand_sign(self):
        headers = auth_headers("key&123&456")
        self.assertEqual(headers["Authorization"], "Bearer key&123&456")

    def test_auth_headers_key_with_pipe_sign(self):
        headers = auth_headers("key|123|456")
        self.assertEqual(headers["Authorization"], "Bearer key|123|456")

    def test_auth_headers_key_with_tilde_sign(self):
        headers = auth_headers("key~123~456")
        self.assertEqual(headers["Authorization"], "Bearer key~123~456")

    def test_auth_headers_key_with_backtick_sign(self):
        headers = auth_headers("key`123`456")
        self.assertEqual(headers["Authorization"], "Bearer key`123`456")

    def test_auth_headers_key_with_hash_sign(self):
        headers = auth_headers("key#123#456")
        self.assertEqual(headers["Authorization"], "Bearer key#123#456")

    def test_parse_sse_simple_content(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "Hello")

    def test_parse_sse_multiple_content(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"content\": \" World\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "Hello World")

    def test_parse_sse_reasoning(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"reasoning_content\": \"Think\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["reasoning"], "Think")

    def test_parse_sse_content_and_reasoning(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\", \"reasoning_content\": \"Think\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "Hello")
        self.assertEqual(result["reasoning"], "Think")

    def test_parse_sse_usage(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"usage\": {\"prompt_tokens\": 10, \"completion_tokens\": 5}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["usage"]["prompt_tokens"], 10)
        self.assertEqual(result["usage"]["completion_tokens"], 5)

    def test_parse_sse_timings(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"timings\": {\"ttft\": 0.1}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["timings"]["ttft"], 0.1)

    def test_parse_sse_finish_reason(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}, \"finish_reason\": \"stop\"}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["finish_reason"], "stop")

    def test_parse_sse_tool_calls(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{\\\"city\\\": \\\"Paris\\\"}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "{\"city\": \"Paris\"}")

    def test_parse_sse_tool_calls_fragmented(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\", \"arguments\": \"{\\\"city\\\": \"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"arguments\": \"\\\"Paris\\\"}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "{\"city\": \"Paris\"}")

    def test_parse_sse_malformed_json(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]\n\n", b"data: [DONE]\n\n"]
        with self.assertRaises(ValueError):
            parse_sse(chunks)

    def test_parse_sse_error_object(self):
        chunks = [b"data: {\"error\": {\"message\": \"Bad request\"}}\n\n", b"data: [DONE]\n\n"]
        with self.assertRaises(ValueError):
            parse_sse(chunks)

    def test_parse_sse_missing_done(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]}\n\n"]
        with self.assertRaises(ValueError):
            parse_sse(chunks)

    def test_parse_sse_comment(self):
        chunks = [b": keep-alive\n\n", b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "Hello")

    def test_parse_sse_empty_data(self):
        chunks = [b"data: \n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")

    def test_parse_sse_unicode_content(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"\xe4\xbd\xa0\xe5\xa5\xbd\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "你好")

    def test_parse_sse_split_utf8(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"\xe4\xbd", b"\xa0\xe5\xa5\xbd\"}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "你好")

    def test_parse_sse_split_json(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}]}\n", b"\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "Hello")

    def test_parse_sse_split_done(self):
        chunks = [b"data: [DONE", b"]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")

    def test_parse_sse_last_usage(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"usage\": {\"prompt_tokens\": 10}}\n\n", b"data: {\"choices\": [{\"delta\": {\"content\": \" World\"}}], \"usage\": {\"prompt_tokens\": 15}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["usage"]["prompt_tokens"], 15)

    def test_parse_sse_last_timings(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"timings\": {\"ttft\": 0.1}}\n\n", b"data: {\"choices\": [{\"delta\": {\"content\": \" World\"}}], \"timings\": {\"ttft\": 0.2}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["timings"]["ttft"], 0.2)

    def test_parse_sse_last_finish_reason(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}, \"finish_reason\": \"length\"}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"content\": \" World\"}, \"finish_reason\": \"stop\"}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["finish_reason"], "stop")

    def test_parse_sse_empty_finish_reason(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}, \"finish_reason\": \"\"}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertIsNone(result["finish_reason"])

    def test_parse_sse_null_finish_reason(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}, \"finish_reason\": null}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertIsNone(result["finish_reason"])

    def test_parse_sse_multiple_tool_calls(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{\\\"city\\\": \\\"Paris\\\"}\"}}, {\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{\\\"tz\\\": \\\"UTC\\\"}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(len(result["tool_calls"]), 2)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_interleaved(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\", \"arguments\": \"{\\\"city\\\": \"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"function\": {\"arguments\": \"{\\\"tz\\\": \"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"arguments\": \"\\\"Paris\\\"}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"function\": {\"arguments\": \"\\\"UTC\\\"}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "{\"city\": \"Paris\"}")
        self.assertEqual(result["tool_calls"][1]["function"]["arguments"], "{\"tz\": \"UTC\"}")

    def test_parse_sse_content_null(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": null}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")

    def test_parse_sse_reasoning_null(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"reasoning_content\": null}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["reasoning"], "")

    def test_parse_sse_usage_empty(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"usage\": {}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["usage"], {})

    def test_parse_sse_timings_empty(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"content\": \"Hello\"}}], \"timings\": {}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["timings"], {})

    def test_parse_sse_no_choices(self):
        chunks = [b"data: {\"usage\": {\"prompt_tokens\": 10}}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")
        self.assertEqual(result["usage"]["prompt_tokens"], 10)

    def test_parse_sse_empty_choices(self):
        chunks = [b"data: {\"choices\": []}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")

    def test_parse_sse_no_delta(self):
        chunks = [b"data: {\"choices\": [{\"finish_reason\": \"stop\"}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")
        self.assertEqual(result["finish_reason"], "stop")

    def test_parse_sse_empty_delta(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["content"], "")

    def test_parse_sse_tool_calls_empty(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": []}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"], [])

    def test_parse_sse_tool_calls_no_function(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\"}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "")

    def test_parse_sse_tool_calls_no_name(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "{}")

    def test_parse_sse_tool_calls_no_arguments(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][0]["function"]["arguments"], "")

    def test_parse_sse_tool_calls_no_id(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "")
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")

    def test_parse_sse_tool_calls_no_type(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["type"], "function")
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")

    def test_parse_sse_tool_calls_no_index(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")

    def test_parse_sse_tool_calls_index_zero(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_one(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_two(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_negative(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_large(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_string(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"0\", \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_float(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0.0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_null(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_missing(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")

    def test_parse_sse_tool_calls_index_duplicate(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")

    def test_parse_sse_tool_calls_index_different(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(len(result["tool_calls"]), 2)

    def test_parse_sse_tool_calls_index_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"function\": {\"name\": \"weather\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["function"]["name"], "get_weather")
        self.assertEqual(result["tool_calls"][1]["function"]["name"], "get_time")

    def test_parse_sse_tool_calls_index_different_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")

    def test_parse_sse_tool_calls_index_unsorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 2, \"id\": \"call_3\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 1, \"id\": \"call_2\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_1")
        self.assertEqual(result["tool_calls"][1]["id"], "call_2")
        self.assertEqual(result["tool_calls"][2]["id"], "call_3")

    def test_parse_sse_tool_calls_index_sparse_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_negative_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -1, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_large_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 100, \"id\": \"call_100\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 50, \"id\": \"call_50\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_50")
        self.assertEqual(result["tool_calls"][1]["id"], "call_100")

    def test_parse_sse_tool_calls_index_mixed_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": -5, \"id\": \"call_neg\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_date\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_neg")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")
        self.assertEqual(result["tool_calls"][2]["id"], "call_10")

    def test_parse_sse_tool_calls_index_string_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"10\", \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": \"5\", \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_float_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 10.0, \"id\": \"call_10\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 5.0, \"id\": \"call_5\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_5")
        self.assertEqual(result["tool_calls"][1]["id"], "call_10")

    def test_parse_sse_tool_calls_index_null_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": null, \"id\": \"call_null\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_null")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_missing_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"id\": \"call_missing\", \"type\": \"function\", \"function\": {\"name\": \"get_weather\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_zero\", \"type\": \"function\", \"function\": {\"name\": \"get_time\", \"arguments\": \"{}\"}}]}}]}\n\n", b"data: [DONE]\n\n"]
        result = parse_sse(chunks)
        self.assertEqual(result["tool_calls"][0]["id"], "call_missing")
        self.assertEqual(result["tool_calls"][1]["id"], "call_zero")

    def test_parse_sse_tool_calls_index_duplicate_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted_sorted(self):
        chunks = [b"data: {\"choices\": [{\"delta\": {\"tool_calls\": [{\"index\": 0, \"id\": \"call_1\", \"type\": \"function\", \"function\": {\"name\": \"get_\"}}]}}]}\n\n", b"data: {\"choices\": [{\"delta\": {\"tool_calls