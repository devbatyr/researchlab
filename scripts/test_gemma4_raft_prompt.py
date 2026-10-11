"""ДИАГНОСТИЧЕСКИЙ СКРИПТ: тест обрезки промпта gemma4 и подсчёта токенов."""

import json
import os
import requests
import time

def test_prompt():
    tr = json.load(open('outputs/2026-10-10/20-14_Raft_consensus_protocol_log_replication_leader_7r36fils/trace.json'))
    query = "Raft consensus protocol: log replication, leader election and split-brain safety guarantees"
    context = tr['content']['context'][0] if isinstance(tr['content']['context'], list) else tr['content']['context']
    
    # Generate prompt manually matching gpt-researcher
    prompt = f'Information: """{context}"""\n\nUsing the above information, answer the following query or task: "{query}" in a detailed report --\n'
    prompt += "STRICT CLOSED-DOMAIN TECHNICAL GROUNDING RULES (MANDATORY):\n1. Facts, registers, bits, hex addresses, numbers, and limits MUST be taken ONLY from the gathered sources/context.\n"

    print(f"Total prompt length in characters: {len(prompt)}")
    
    # Test 1: Check token count via /api/tokenize or chat eval
    payload = {
        "model": "gemma4:12b",
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "stream": False,
        "options": {
            "num_predict": 100
        }
    }
    
    print("Sending request to Ollama...")
    t0 = time.time()
    resp = requests.post("http://192.168.1.20:11434/api/chat", json=payload, timeout=120)
    dt = time.time() - t0
    data = resp.json()
    
    print(f"Elapsed: {dt:.1f}s")
    print(f"prompt_eval_count: {data.get('prompt_eval_count')}")
    print(f"eval_count: {data.get('eval_count')}")
    print(f"done_reason: {data.get('done_reason')}")
    msg = data.get('message', {})
    thinking = msg.get('thinking', '')
    content = msg.get('content', '')
    print(f"thinking length: {len(thinking)}")
    print(f"content length: {len(content)}")
    print("Thinking sample:", repr(thinking[:200]))
    print("Content sample:", repr(content[:200]))

if __name__ == "__main__":
    test_prompt()
