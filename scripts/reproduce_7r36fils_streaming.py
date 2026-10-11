"""ДИАГНОСТИЧЕСКИЙ СКРИПТ: воспроизведение пустого ответа 7r36fils в потоковом режиме."""

import asyncio
import json
import os
import time
from langchain_community.chat_models import ChatOllama
from langchain_core.messages import SystemMessage, HumanMessage

async def main():
    base_dir = '/app' if os.path.exists('/app/outputs') else '.'
    trace_file = os.path.join(base_dir, 'outputs/2026-10-10/20-14_Raft_consensus_protocol_log_replication_leader_7r36fils/trace.json')
    tr = json.load(open(trace_file))
    query = "Raft consensus protocol: log replication, leader election and split-brain safety guarantees"
    context = tr['content']['context'][0] if isinstance(tr['content']['context'], list) else tr['content']['context']
    
    agent_role_prompt = "You are an Infrastructure Subsystems & Runtime Research Specialist."
    content = f'Information: """{context}"""\n\nUsing the above information, answer the following query or task: "{query}" in a detailed report --\n'
    content += "STRICT CLOSED-DOMAIN TECHNICAL GROUNDING RULES (MANDATORY):\n1. Facts, registers, bits, hex addresses, numbers, and limits MUST be taken ONLY from the gathered sources/context.\n"

    print(f"Context length: {len(context)}, Prompt content length: {len(content)}")
    
    # Initialize ChatOllama exactly like GenericLLMProvider
    llm = ChatOllama(
        base_url="http://192.168.1.20:11434",
        model="gemma4:12b",
        num_ctx=32768,
        temperature=0.35,
    )
    
    messages = [
        SystemMessage(content=agent_role_prompt),
        HumanMessage(content=content)
    ]
    
    print("Starting astream...")
    t0 = time.time()
    response = ""
    chunk_count = 0
    empty_chunk_count = 0
    first_non_empty_time = None
    
    async for chunk in llm.astream(messages):
        chunk_count += 1
        c = chunk.content
        if c:
            if first_non_empty_time is None:
                first_non_empty_time = time.time() - t0
                print(f"First non-empty chunk at {first_non_empty_time:.1f}s: {repr(c[:50])}")
            response += c
        else:
            empty_chunk_count += 1
            if empty_chunk_count % 100 == 0:
                print(f"[{time.time()-t0:.1f}s] {empty_chunk_count} empty chunks received (thinking)...")

    dt = time.time() - t0
    print(f"\nDone in {dt:.1f}s!")
    print(f"Total chunks: {chunk_count}")
    print(f"Empty chunks (thinking): {empty_chunk_count}")
    print(f"Response length: {len(response)} chars")
    print(f"Response sample: {repr(response[:300])}")

if __name__ == "__main__":
    asyncio.run(main())
