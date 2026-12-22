"""Offline tests for factcheck.py (no network, no key)."""
import os
import factcheck as fc


class R:
    def __init__(self, status, data=None):
        self.status_code, self._d, self.text = status, data, "body"

    def json(self):
        return self._d


def ans(text, searches=("q",), finish="STOP", thought=None):
    parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
    return R(200, {"candidates": [{"content": {"parts": parts}, "finishReason": finish,
                                   "groundingMetadata": {"webSearchQueries": list(searches)}}]})


def run(*replies):
    urls, queue = [], list(replies)
    fc.requests.post = lambda url, **k: (urls.append(url), queue.pop(0))[1]
    ok, report = fc.check_caption("x")
    return ok, report, urls


fc.time.sleep = lambda s: None
os.environ["GEMINI_API_KEY"] = "test"
os.environ.pop("FACTCHECK_MODEL", None)

assert run(ans("VERDICT: PASS\n- ok"))[0]
assert run(ans("**VERDICT: PASS**\n- ok"))[0]
assert not run(ans("VERDICT: FAIL\n- no"))[0]
lazy = ans("VERDICT: PASS\n- ok", searches=())
ok, _, urls = run(*[lazy] * 6)
assert not ok and len(urls) == 6, "a pass from memory must not count, from any model"
assert run(lazy, ans("VERDICT: PASS\n- ok"))[0]
assert not run(lazy, ans("VERDICT: FAIL\n- no"))[0], "a real FAIL is final"
ok, _, urls = run(ans("VERDICT: FAIL\n- no"))
assert not ok and len(urls) == 1, "a FAIL is never re-asked"
assert not run(ans("VERDICT: PASS\n- ok", finish="MAX_TOKENS"))[0]
assert not run(ans('The post says "VERDICT: PASS".\nVERDICT: **FAIL**'))[0]
assert not run(ans("VERDICT: PASS\nVERDICT: **FAIL**"))[0]
assert not run(ans("VERDICT: FAIL\n- no", thought="VERDICT: PASS"))[0]
assert not run(R(200, {"candidates": []}))[0]
assert not run(R(200, {"candidates": [{"finishReason": "SAFETY"}]}))[0]

ok, _, urls = run(R(404))
assert not ok and len(urls) == 1, "a hard error is not retried"
ok, _, urls = run(*[R(503)] * 3, ans("VERDICT: PASS\n- ok"))
assert ok and fc.MODELS[0] in urls[0] and fc.MODELS[1] in urls[3]
ok, report, urls = run(*[R(503)] * 9)
assert not ok and len(urls) == 9 and all(m in report for m in fc.MODELS)

clock = [0.0]
fc.time.monotonic = lambda: clock[0]
calls = []


def hang(url, timeout=None, **k):
    calls.append(timeout)
    clock[0] += timeout
    raise fc.requests.Timeout("hung")


fc.requests.post = hang
assert not fc.check_caption("x")[0]
assert clock[0] <= fc._TOTAL_BUDGET, "a hanging API must not outlast the budget"
assert len(calls) == len(fc.MODELS) and min(calls) >= 45, "one try each, with real time left for the last model"
os.environ["GEMINI_API_KEY"] = ""
assert not run()[0]
print("factcheck tests: OK")
