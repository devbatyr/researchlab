"""MP-41 step 2: the judge (prompt, grouping, parsing, deadline) against a fake Ollama; the labelled set evals/judge_labels.yaml."""

import json
from collections import Counter
from pathlib import Path

import pytest
import yaml
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.services.judge import (
    MAX_CLAIMS_PER_CALL,
    SYSTEM_PROMPT,
    VERDICTS,
    Claim,
    Source,
    build_messages,
    group_claims,
    is_error_verdict,
    judge_claims,
    parse_verdicts,
    select_chunks,
)

LABELS = Path(__file__).resolve().parents[2] / "evals" / "judge_labels.yaml"


def test_source_header_has_tier_type_and_version():
    s = Source(3, "http://dpdk.readthedocs.org/en/v16.04/x.html", "t", "secondary", "docs", "16.04", True)
    assert s.header() == "[3] Source: http://dpdk.readthedocs.org/en/v16.04/x.html | Tier: secondary | Type: docs | Version: 16.04 (old)"
    assert Source(1, "https://a.org", "t").header() == "[1] Source: https://a.org"


def test_prompt_has_the_proposal_rule_the_headers_and_numbered_claims():
    srcs = [Source(1, "https://lwn.net/Articles/879724", "text one", "secondary", "article"), Source(2, "https://man7.org/x", "text two", "primary", "docs")]
    msgs = build_messages(srcs, [Claim(1, "A [1].", (1,)), Claim(2, "B [2].", (2,))])
    assert msgs[0]["role"] == "system" and "proposal_or_outdated" in msgs[0]["content"] and "mailing-list or article" in SYSTEM_PROMPT
    assert "(old)" in SYSTEM_PROMPT and "Never use your own knowledge" in SYSTEM_PROMPT
    user = msgs[1]["content"]
    assert "[1] Source: https://lwn.net/Articles/879724 | Tier: secondary | Type: article\ntext one" in user and "[2] Source: https://man7.org/x" in user
    assert "1. A [1].\n2. B [2]." in user


def test_claims_with_the_same_cited_set_share_a_call_and_a_call_has_at_most_20_claims():
    claims = [Claim(i, f"c{i}", (1, 2)) for i in range(45)] + [Claim(100, "other", (3,)), Claim(101, "also", (2, 1))]
    groups = group_claims(claims)
    sizes = [(k, len(b)) for k, b in groups]
    assert sizes == [((1, 2), 20), ((1, 2), 20), ((1, 2), 6), ((3,), 1)] and MAX_CLAIMS_PER_CALL == 20


def test_long_sources_keep_the_chunks_that_share_words_with_the_claims():
    filler = "lorem ipsum dolor sit amet " * 400
    text = filler + " The IORING_REGISTER_TX_CTX operation registers a context. " + filler
    cut = select_chunks(text, [Claim(1, "uses IORING_REGISTER_TX_CTX", (1,))], limit=3000)
    assert "IORING_REGISTER_TX_CTX" in cut and len(cut) <= 3100
    assert select_chunks("short", [], limit=100) == "short"


def test_parse_verdicts_accepts_json_and_fills_the_missing():
    ids = [1, 2, 3]
    ok = json.dumps({"verdicts": [{"id": 1, "verdict": "supported", "reason": "r", "quote": "q"},
                                  {"id": 2, "verdict": "Contradicted", "reason": "r", "quote": ""}, {"id": 3, "verdict": "nonsense", "reason": "", "quote": ""}]})
    p = parse_verdicts(ok, ids)
    assert p[1]["verdict"] == "supported" and p[2]["verdict"] == "contradicted" and p[3]["verdict"] == "cannot_tell"
    assert parse_verdicts("garbage", ids)[2]["verdict"] == "cannot_tell"
    assert parse_verdicts('text before [{"id": 1, "verdict": "not_supported", "reason": "x", "quote": ""}]', [1])[1]["verdict"] == "not_supported"
    assert set(VERDICTS) == {"supported", "not_supported", "contradicted", "cannot_tell", "proposal_or_outdated"}
    assert [is_error_verdict(v) for v in VERDICTS] == [False, True, True, False, True]


async def _server(handler):
    app = web.Application()
    app.router.add_post("/api/chat", handler)
    server = TestServer(app)
    await server.start_server()
    return server


async def test_judge_claims_calls_per_group_with_local_numbers_and_maps_the_verdicts_back():
    seen = []

    async def handler(request):
        body = await request.json()
        seen.append(body)
        n = body["messages"][1]["content"].count("\n1. ") + body["messages"][1]["content"].count("\n2. ")
        verdicts = [{"id": i, "verdict": "not_supported" if "bad" in body["messages"][1]["content"] else "supported", "reason": "r", "quote": ""} for i in range(1, n + 1)]
        return web.json_response({"message": {"content": json.dumps({"verdicts": verdicts})}, "prompt_eval_count": 100, "eval_count": 10})

    server = await _server(handler)
    try:
        srcs = {1: Source(1, "https://a.org", "alpha"), 2: Source(2, "https://b.org", "beta bad")}
        claims = [Claim(10, "x [1]", (1,)), Claim(11, "y [1]", (1,)), Claim(12, "z [2]", (2,))]
        v, st = await judge_claims(srcs, claims, base_url=f"http://{server.host}:{server.port}", model="m", think=True)
    finally:
        await server.close()
    assert [v[10]["verdict"], v[11]["verdict"], v[12]["verdict"]] == ["supported", "supported", "not_supported"]
    assert st.calls == 2 and st.prompt_tokens == 200 and st.output_tokens == 20 and not st.timeout
    assert seen[0]["think"] is True and seen[0]["format"]["required"] == ["verdicts"] and seen[0]["options"]["temperature"] == 0
    assert "alpha" in seen[0]["messages"][1]["content"] and "beta" not in seen[0]["messages"][1]["content"]  # only the cited source


async def test_judge_stops_at_the_deadline_and_a_failed_call_is_counted():
    async def handler(request):
        return web.Response(status=500)

    server = await _server(handler)
    try:
        srcs = {1: Source(1, "https://a.org", "alpha")}
        v, st = await judge_claims(srcs, [Claim(1, "x", (1,))], base_url=f"http://{server.host}:{server.port}", model="m")
        assert v == {} and st.failed_calls == 1 and st.calls == 0
        v2, st2 = await judge_claims(srcs, [Claim(1, "x", (1,))], base_url=f"http://{server.host}:{server.port}", model="m", deadline_s=0.5)
        assert st2.timeout is True and v2 == {}
    finally:
        await server.close()


async def test_a_claim_whose_source_is_not_in_the_context_is_cannot_tell():
    v, st = await judge_claims({}, [Claim(1, "x [9]", (9,))], base_url="http://127.0.0.1:9", model="m")
    assert v[1]["verdict"] == "cannot_tell" and st.calls == 0


# ---- the labelled set -----------------------------------------------------------------------------------------------------------


def test_labelled_set_composition():
    labels = yaml.safe_load(LABELS.read_text(encoding="utf-8"))["labels"]
    normal = [x for x in labels if x.get("group", "normal") == "normal"]
    assert len(normal) >= 30 and len({x["id"] for x in labels}) == len(labels)
    c = Counter(x["label"] for x in normal)
    assert set(c) <= {"supported", "not_supported", "contradicted", "proposal_or_outdated"} and c["supported"] >= 15
    assert sum(v for k, v in c.items() if k != "supported") >= 15 + 3
    assert {"h01", "h02", "h03"} <= {x["id"] for x in labels}
    for x in labels:
        assert x["statement"] and x["why"] and x["run_id"] and (x.get("cited") or x.get("cited_urls"))
        if x["label"] == "supported":
            assert x.get("quote"), f"{x['id']}: a supported label needs a quote from the chunk"
    assert len({x["topic"] for x in normal}) >= 5
