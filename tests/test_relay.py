#!/usr/bin/env python3
"""The relay to a real model, against a stand-in upstream that behaves like the one that exposed the gaps:
it refuses a request that declares tools unless `reasoning_effort` is set, and says why.

    python3 tests/test_relay.py

What is checked: the upstream's own words reach the caller (they were hidden behind "400 Bad Request");
extra request fields can be set (environment or API) and fix that refusal; an empty saved upstream does
not switch off one the environment sets; the routing view says what really answers; and a streamed answer
keeps its tool calls, finish reason and usage, from either upstream format to any client.
"""

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kit import ANTHROPIC_KEY, OPENAI_KEY, Sim, free_port, run_cases  # noqa: E402

REFUSAL = ("Function tools with reasoning_effort are not supported for the-model in /v1/chat/completions. "
           "To use function tools, set reasoning_effort to 'none'.")
TOOLS = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}}}]
SEEN = []


def openai_stream(ask):
    """What an OpenAI-style upstream streams: two tool calls in fragments by index, or plain text."""
    def part(index, **fields):
        return {"choices": [{"index": 0, "delta": {"tool_calls": [dict(fields, index=index)]}}]}
    if ask == "answer in words":
        events = [{"choices": [{"index": 0, "delta": {"content": piece}}]} for piece in ("from the ", "stand-in")]
        finish = "stop"
    else:
        events = [part(0, id="call_a", type="function", function={"name": "lookup", "arguments": ""}),
                  part(0, function={"arguments": '{"q": '}),
                  part(1, id="call_b", type="function", function={"name": "lookup", "arguments": ""}),
                  part(1, function={"arguments": '{"q": "two"}'}),
                  part(0, function={"arguments": '"one"}'})]
        finish = "tool_calls"
    if ask == "cut short":
        return events[:2]
    return events + [{"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
                     {"choices": [], "usage": {"prompt_tokens": 31, "completion_tokens": 9}}, "[DONE]"]


def anthropic_stream(ask):
    """The same as an Anthropic upstream streams it."""
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 31, "output_tokens": 1}}},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_a", "name": "lookup", "input": {}}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"q": '}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '"one"}'}},
              {"type": "content_block_stop", "index": 0},
              {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 9}},
              {"type": "message_stop"}]
    return events[:3] if ask == "cut short" else events


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        SEEN.append(body)
        if body.get("stream") and (not body.get("tools") or "reasoning_effort" in body or self.path.endswith("/v1/messages")):
            stream = anthropic_stream if self.path.endswith("/v1/messages") else openai_stream
            asked = [m["content"] for m in body["messages"] if m.get("role") == "user"][-1]
            raw = "".join("data: %s\n\n" % (e if isinstance(e, str) else json.dumps(e)) for e in stream(asked)).encode()
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if body.get("tools") and "reasoning_effort" not in body:
            out, status = {"error": {"message": REFUSAL, "type": "invalid_request_error"}}, 400
        else:
            out, status = {"choices": [{"message": {"role": "assistant", "content": "from the stand-in"}}]}, 200
        raw = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def stand_in():
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % port


UP, UP_URL = stand_in()
ENV = {"LLMSIM_UPSTREAM": UP_URL, "LLMSIM_UPSTREAM_KEY": "k", "LLMSIM_UPSTREAM_MODEL": "the-model"}


def case_an_upstream_refusal_reaches_the_caller_in_its_own_words(sim):
    status, body = sim.chat("hello there", tools=TOOLS)
    text = json.dumps(body)
    assert status == 502, (status, text)
    assert "answered 400" in text and "Function tools with reasoning_effort" in text, text
    assert "could not reach" not in text, text


def case_the_same_refusal_is_reported_when_streaming(sim):
    status, body = sim.chat("hello there", tools=TOOLS, stream=True)
    text = body if isinstance(body, str) else json.dumps(body)
    assert status == 502 and "Function tools with reasoning_effort" in text, (status, text[:400])


def case_extra_fields_set_through_the_api_fix_the_refusal(sim):
    status, body = sim.api("POST", "/api/ui/config", {"upstream": {"params": {"reasoning_effort": "none"}}})
    assert status == 200 and body["config"]["upstream"]["params"] == {"reasoning_effort": "none"}, (status, body)
    SEEN.clear()
    status, body = sim.chat("hello there", tools=TOOLS)
    assert status == 200 and "from the stand-in" in json.dumps(body), (status, body)
    assert SEEN[-1]["reasoning_effort"] == "none" and SEEN[-1]["model"] == "the-model", SEEN[-1]


def case_extra_fields_never_override_what_llmsim_builds(sim):
    sim.api("POST", "/api/ui/config", {"upstream": {"params": {"reasoning_effort": "none", "model": "other", "messages": []}}})
    SEEN.clear()
    sim.chat("hello there", tools=TOOLS)
    assert SEEN[-1]["model"] == "the-model" and SEEN[-1]["messages"], SEEN[-1]


def case_extra_fields_that_are_not_an_object_are_refused(sim):
    for bad in ([1, 2], "{not json", "[1]", {"x": "y" * 3000}):
        status, body = sim.api("POST", "/api/ui/config", {"upstream": {"params": bad}})
        assert status == 400 and "JSON object" in json.dumps(body), (bad, status, body)


def case_extra_fields_can_come_from_the_environment():
    sim = Sim(env=dict(ENV, LLMSIM_UPSTREAM_PARAMS='{"reasoning_effort": "none"}')).start()
    try:
        SEEN.clear()
        status, body = sim.chat("hello there", tools=TOOLS)
        assert status == 200 and SEEN[-1]["reasoning_effort"] == "none", (status, body)
    finally:
        sim.stop()


def case_an_empty_saved_upstream_does_not_switch_off_the_environments():
    work = tempfile.mkdtemp()
    with open(os.path.join(work, "config.json"), "w") as fh:
        json.dump({"routing": {"default": "relay", "models": {}},
                   "upstream": {"url": "", "key": "", "model": "gpt-4o-mini", "format": "openai", "fallback": False}}, fh)
    sim = Sim(workdir=work, env=dict(ENV, LLMSIM_UPSTREAM_PARAMS='{"reasoning_effort": "none"}')).start()
    try:
        status, body = sim.chat("hello there")
        assert status == 200 and "from the stand-in" in json.dumps(body), (status, body)
        shown = sim.api("GET", "/api/ui/state")[1]["config"]
        assert shown["upstream"]["url"] == UP_URL and shown["upstream"]["keySet"], shown["upstream"]
    finally:
        sim.stop()


def case_the_routing_view_says_what_really_answers():
    sim = Sim().start()                      # no upstream at all
    try:
        status, body = sim.api("PUT", "/api/routing", {"default": "relay"})
        assert status == 200, body
        view = sim.api("GET", "/api/routing")[1]
        assert (view["default"], view["effective"]) == ("relay", "scripted"), view
        assert "no upstream" in view["warning"], view
        assert sim.chat("hello there")[0] == 200
    finally:
        sim.stop()


def events_of(text):
    return [json.loads(line[6:]) for line in str(text).splitlines() if line.startswith("data: ") and line != "data: [DONE]"]


def streamed_chat(sim, ask):
    status, text = sim.chat(ask, tools=TOOLS, stream=True, stream_options={"include_usage": True})
    assert status == 200, (status, text)
    calls, said, finish, usage, error = {}, "", None, None, None
    for ev in events_of(text):
        usage, error = ev.get("usage") or usage, ev.get("error") or error
        for choice in ev.get("choices") or []:
            said += choice["delta"].get("content") or ""
            finish = choice.get("finish_reason") or finish
            for c in choice["delta"].get("tool_calls") or []:
                calls[c["index"]] = (c["id"], c["function"]["name"], json.loads(c["function"]["arguments"]))
    return [calls[i] for i in sorted(calls)], said, finish, usage, error


def streamed_messages(sim, ask):
    status, text = sim.api("POST", "/anthropic/v1/messages",
                           {"model": "claude-sonnet-5", "max_tokens": 100, "stream": True, "messages": [{"role": "user", "content": ask}],
                            "tools": [{"name": "lookup", "input_schema": {"type": "object", "properties": {}}}]},
                           {"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01"})
    assert status == 200, (status, text)
    events = events_of(text)
    calls = [e["content_block"] for e in events if e["type"] == "content_block_start" and e["content_block"]["type"] == "tool_use"]
    args = [json.loads(e["delta"]["partial_json"]) for e in events if e.get("delta", {}).get("type") == "input_json_delta"]
    last = [e for e in events if e["type"] == "message_delta"]
    return [(c["id"], c["name"], a) for c, a in zip(calls, args)], last[0] if last else None, events


def streaming_sim(fmt="openai"):
    sim = Sim(env=dict(ENV, LLMSIM_UPSTREAM_FORMAT=fmt, LLMSIM_UPSTREAM_PARAMS='{"reasoning_effort": "none"}')).start()
    status, body = sim.api("PUT", "/api/routing", {"default": "relay"})
    assert status == 200, body
    return sim


BOTH_CALLS = [("call_a", "lookup", {"q": "one"}), ("call_b", "lookup", {"q": "two"})]


def case_a_streamed_answer_keeps_its_tool_calls_finish_reason_and_usage():
    sim = streaming_sim()
    try:
        SEEN.clear()
        calls, _, finish, usage, _ = streamed_chat(sim, "look both up")
        assert calls == BOTH_CALLS and finish == "tool_calls", (calls, finish)
        assert (usage["prompt_tokens"], usage["completion_tokens"]) == (31, 9), usage
        assert SEEN[-1]["stream_options"] == {"include_usage": True}, SEEN[-1]
        captured = sim.api("GET", "/api/captures")[1]["captures"][-1]
        assert captured["calls"] == ["lookup", "lookup"], captured
        calls, last, _ = streamed_messages(sim, "look both up")
        assert calls == BOTH_CALLS and last["delta"]["stop_reason"] == "tool_use", (calls, last)
        assert (last["usage"]["input_tokens"], last["usage"]["output_tokens"]) == (31, 9), last
        status, text = sim.api("POST", "/openai/v1/responses", {"model": "gpt-5", "input": "look both up", "stream": True, "tools": [
            {"type": "function", "name": "lookup", "parameters": {"type": "object", "properties": {}}}]},
            {"Authorization": "Bearer " + OPENAI_KEY})
        items = [e["item"] for e in events_of(text) if e.get("type") == "response.output_item.done"]
        assert [(i["call_id"], i["name"], json.loads(i["arguments"])) for i in items] == BOTH_CALLS, (status, items)
    finally:
        sim.stop()


def case_an_anthropic_upstream_streams_its_tool_calls_too():
    sim = streaming_sim("anthropic")
    try:
        calls, _, finish, usage, _ = streamed_chat(sim, "look it up")
        assert calls == [("toolu_a", "lookup", {"q": "one"})] and finish == "tool_calls", (calls, finish)
        assert (usage["prompt_tokens"], usage["completion_tokens"]) == (31, 9), usage
        calls, last, _ = streamed_messages(sim, "look it up")
        assert calls == [("toolu_a", "lookup", {"q": "one"})] and last["delta"]["stop_reason"] == "tool_use", (calls, last)
    finally:
        sim.stop()


def case_streamed_text_still_arrives_with_the_upstreams_usage():
    sim = streaming_sim()
    try:
        calls, said, finish, usage, _ = streamed_chat(sim, "answer in words")
        assert (calls, said, finish) == ([], "from the stand-in", "stop"), (calls, said, finish)
        assert (usage["prompt_tokens"], usage["completion_tokens"]) == (31, 9), usage
    finally:
        sim.stop()


def case_a_stream_the_upstream_cuts_short_is_not_called_finished():
    for fmt in ("openai", "anthropic"):
        sim = streaming_sim(fmt)
        try:
            status, text = sim.chat("cut short", tools=TOOLS, stream=True)
            assert "before the answer was finished" in str(text), (fmt, status, text)
            assert '"finish_reason": "stop"' not in str(text), (fmt, text)
        finally:
            sim.stop()


def make_sim():
    return Sim(env=ENV)


if __name__ == "__main__":
    # Cases that start their own LLMSim take no argument; the others share one with the stand-in as upstream.
    shared = [case_an_upstream_refusal_reaches_the_caller_in_its_own_words, case_the_same_refusal_is_reported_when_streaming,
              case_extra_fields_set_through_the_api_fix_the_refusal, case_extra_fields_never_override_what_llmsim_builds,
              case_extra_fields_that_are_not_an_object_are_refused]
    own = [case_extra_fields_can_come_from_the_environment, case_an_empty_saved_upstream_does_not_switch_off_the_environments,
           case_the_routing_view_says_what_really_answers,
           case_a_streamed_answer_keeps_its_tool_calls_finish_reason_and_usage, case_an_anthropic_upstream_streams_its_tool_calls_too,
           case_streamed_text_still_arrives_with_the_upstreams_usage, case_a_stream_the_upstream_cuts_short_is_not_called_finished]
    failed = 0
    sim = make_sim().start()
    try:
        for case in shared + own:
            try:
                case(sim) if case in shared else case()
                print("  ok    %s" % case.__name__[5:].replace("_", " "))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print("  FAIL  %s\n        %s: %s" % (case.__name__[5:].replace("_", " "), type(exc).__name__, str(exc)[:700]))
    finally:
        sim.stop()
    print("\n%d passed, %d failed" % (len(shared) + len(own) - failed, failed))
    sys.exit(1 if failed else 0)
