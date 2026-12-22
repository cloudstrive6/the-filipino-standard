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
assert not run(ans("VERDICT: PASS\n- ok", searches=()))[0], "a pass from memory must not count"
assert not run(ans("VERDICT: PASS\n- ok", finish="MAX_TOKENS"))[0]
assert not run(ans('The post says "VERDICT: PASS".\nVERDICT: **FAIL**'))[0]
assert not run(ans("VERDICT: PASS\nVERDICT: **FAIL**"))[0]
assert not run(ans("VERDICT: FAIL\n- no", thought="VERDICT: PASS"))[0]
assert not run(R(200, {"candidates": []}))[0]
assert not run(R(200, {"candidates": [{"finishReason": "SAFETY"}]}))[0]

ok, _, urls = run(R(404))
assert not ok and len(urls) == 1, "a hard error is not retried"
ok, _, urls = run(*[R(503)] * 4, ans("VERDICT: PASS\n- ok"))
assert ok and fc.DEFAULT_MODEL in urls[0] and fc.FALLBACK_MODEL in urls[4]
ok, report, urls = run(*[R(503)] * 8)
assert not ok and len(urls) == 8 and "503" in report
os.environ["GEMINI_API_KEY"] = ""
assert not run()[0]
print("factcheck tests: OK")
