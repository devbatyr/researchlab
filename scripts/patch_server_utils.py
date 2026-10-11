import os
import sys

MARKER_PREFIX = "# researchlab-patch:"


def apply(path: str, patch_id: str, old: str, new: str, add_marker: bool = True) -> None:
    if not os.path.exists(path):
        sys.exit(f"FATAL: Target file {path} not found for patch {patch_id}.")

    with open(path, "r", encoding="utf-8") as f:
        src = f.read()

    marker = f"{MARKER_PREFIX}{patch_id}"
    if marker in src or (not add_marker and new in src):
        print(f"[{patch_id}] Already applied to {path}.")
        return

    if old not in src:
        if new in src:
            print(f"[{patch_id}] Already applied to {path}.")
            return
        sys.exit(
            f"FATAL: Patch {patch_id}: anchor not found in {path}. "
            "Upstream changed — update the patch."
        )

    if add_marker:
        leading_spaces = len(old) - len(old.lstrip(" "))
        indent = " " * leading_spaces
        replacement = f"{indent}{marker}\n{new}"
    else:
        replacement = new

    src = src.replace(old, replacement, 1)

    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"[{patch_id}] Successfully applied to {path}.")


print("Starting researchlab backend patching...")

# 1. Patch server_utils.py (filename length fix for Cyrillic/UTF-8)
su_path = "/usr/src/app/backend/server/server_utils.py"
su_old = """    truncated_task = task[:max_task_length] if len(task) > max_task_length else task
    
    # Reassemble and clean the filename
    sanitized = f"{prefix}_{timestamp}_{truncated_task}"
    return re.sub(r"[^\\w\\s-]", "", sanitized).strip()"""
su_new = """    task = re.sub(r"[^\\w\\s-]", "", task).strip()
    while len(f"{prefix}_{timestamp}_{task}.docx".encode("utf-8")) > 160 and len(task) > 0:
        task = task[:-1].strip()
    return f"{prefix}_{timestamp}_{task}\""""
apply(su_path, "patch_1_server_utils_filename", su_old, su_new)

# 2. Patch GenericLLMProvider for Ollama num_ctx (default 32768)
base_path = "/usr/src/app/gpt_researcher/llm_provider/generic/base.py"
base_old = '            llm = ChatOllama(base_url=os.environ["OLLAMA_BASE_URL"], **kwargs)'
base_new = """            num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
            kwargs.setdefault("num_ctx", num_ctx)
            llm = ChatOllama(base_url=os.environ["OLLAMA_BASE_URL"], **kwargs)"""
apply(base_path, "patch_2_ollama_num_ctx", base_old, base_new)

# 2b. Patch GenericLLMProvider to pass think parameter and handle reasoning exhaustion fallback
base_old_2b = """    async def get_chat_response(self, messages, stream, websocket=None):
        if not stream:
            # Getting output from the model chain using ainvoke for asynchronous invoking
            output = await self.llm.ainvoke(messages)

            return output.content

        else:
            return await self.stream_response(messages, websocket)

    async def stream_response(self, messages, websocket=None):
        paragraph = ""
        response = ""

        # Streaming the response using the chain astream method from langchain
        async for chunk in self.llm.astream(messages):
            content = chunk.content
            if content is not None:
                response += content
                paragraph += content
                if "\\n" in paragraph:
                    await self._send_output(paragraph, websocket)
                    paragraph = ""

        if paragraph:
            await self._send_output(paragraph, websocket)

        return response"""

base_new_2b = """    async def get_chat_response(self, messages, stream, websocket=None):
        call_kwargs = {}
        if getattr(self, "provider", None) == "ollama":
            think_val = os.environ.get("OLLAMA_THINK", "false").lower()
            call_kwargs["think"] = think_val in ("true", "1", "yes")

        if not stream:
            output = await self.llm.ainvoke(messages, **call_kwargs)
            return output.content
        else:
            return await self.stream_response(messages, websocket, call_kwargs=call_kwargs)

    async def stream_response(self, messages, websocket=None, call_kwargs: dict = None):
        paragraph = ""
        response = ""
        call_kwargs = call_kwargs or {}

        async for chunk in self.llm.astream(messages, **call_kwargs):
            content = chunk.content
            if content is not None:
                response += content
                paragraph += content
                if "\\n" in paragraph:
                    await self._send_output(paragraph, websocket)
                    paragraph = ""

        if paragraph:
            await self._send_output(paragraph, websocket)

        # Safety fallback: if streaming returned empty content (reasoning exhaustion), retry via ainvoke(think=False)
        if not response.strip() and getattr(self, "provider", None) == "ollama":
            import logging
            logging.getLogger("gpt_researcher").warning(
                "Ollama stream returned empty content. Retrying with think=False via ainvoke..."
            )
            retry_out = await self.llm.ainvoke(messages, think=False)
            response = retry_out.content or ""
            if response and websocket:
                await self._send_output(response, websocket)

        return response"""
apply(base_path, "patch_2b_ollama_think_and_fallback", base_old_2b, base_new_2b)

# 3. Patch GPTResearcher agent.py to respect custom role and sync language
agent_path = "/usr/src/app/gpt_researcher/agent.py"
agent_old = """        self.headers = headers or {}
        self.research_costs = 0.0"""
agent_new = """        self.headers = headers or {}
        if self.headers and self.headers.get("agent_role_prompt"):
            if not self.agent or self.agent == "Default Agent":
                self.agent = self.headers.get("agent_name", self.agent)
            if not self.role:
                self.role = self.headers.get("agent_role_prompt", self.role)
        # Automatic language detection & sync with config (E1/E3)
        req_lang = self.headers.get("language") if self.headers else None
        if req_lang:
            self.cfg.language = req_lang
        else:
            self.cfg.language = getattr(self.cfg, "language", "english")
        self.research_costs = 0.0"""
apply(agent_path, "patch_3_agent_init_role_lang", agent_old, agent_new)

# 4. Patch ResearchConductor in researcher.py to inject subquery_guidance and headers
researcher_path = "/usr/src/app/gpt_researcher/skills/researcher.py"
researcher_old = """        outline = await plan_research_outline(
            query=query,
            search_results=search_results,
            agent_role_prompt=self.researcher.role,
            cfg=self.researcher.cfg,
            parent_query=self.researcher.parent_query,
            report_type=self.researcher.report_type,
            cost_callback=self.researcher.add_costs,
        )"""
researcher_new = """        role_prompt = self.researcher.role
        if self.researcher.headers and self.researcher.headers.get("subquery_guidance"):
            role_prompt = f"{role_prompt}\\n\\nSearch Strategy & Directives:\\n{self.researcher.headers['subquery_guidance']}"
        outline = await plan_research_outline(
            query=query,
            search_results=search_results,
            agent_role_prompt=role_prompt,
            cfg=self.researcher.cfg,
            parent_query=self.researcher.parent_query,
            report_type=self.researcher.report_type,
            cost_callback=self.researcher.add_costs,
            headers=self.researcher.headers,
            websocket=self.researcher.websocket,
        )"""
apply(researcher_path, "patch_4_researcher_subquery_guidance", researcher_old, researcher_new)

# 4b. Patch researcher.py to import re and filter Cyrillic/CJK queries from sub_queries (D1)
res_import_old = "import asyncio"
res_import_new = "import asyncio\nimport re"
apply(researcher_path, "patch_4_import_re", res_import_old, res_import_new)

res_old_vs = """        sub_queries = await self.plan_research(query)
        # If this is not part of a sub researcher, add original query to research for better results
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)"""
res_new_vs = """        sub_queries = await self.plan_research(query)
        # If this is not part of a sub researcher, add original query to research for better results
        if self.researcher.report_type != "subtopic_report":
            if not re.search(r"[\\u4e00-\\u9fff\\u3400-\\u4dbf\\u3000-\\u303f\\uff00-\\uffef\\uac00-\\ud7af\\u0400-\\u04ff]", query):
                sub_queries.append(query)"""
apply(researcher_path, "patch_4b_d1_vs_filter_query", res_old_vs, res_new_vs)

res_old_ws = """        sub_queries = await self.plan_research(query, query_domains)
        self.logger.info(f"Generated sub-queries: {sub_queries}")
        
        # If this is not part of a sub researcher, add original query to research for better results
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)"""
res_new_ws = """        sub_queries = await self.plan_research(query, query_domains)
        self.logger.info(f"Generated sub-queries: {sub_queries}")
        
        # If this is not part of a sub researcher, add original query to research for better results
        if self.researcher.report_type != "subtopic_report":
            if not re.search(r"[\\u4e00-\\u9fff\\u3400-\\u4dbf\\u3000-\\u303f\\uff00-\\uffef\\uac00-\\ud7af\\u0400-\\u04ff]", query):
                sub_queries.append(query)"""
apply(researcher_path, "patch_4c_d1_ws_filter_query", res_old_ws, res_new_ws)

# 5. Patch query_processing.py to pass role, headers, and apply C1 & C6 filtering
qp_path = "/usr/src/app/gpt_researcher/actions/query_processing.py"

qp_import_old = "import json_repair"
qp_import_new = "import json_repair\nimport re"
apply(qp_path, "patch_5_import_re", qp_import_old, qp_import_new)

qp_old_5a_sig = """async def plan_research_outline(
    query: str,
    search_results: List[Dict[str, Any]],
    agent_role_prompt: str,
    cfg: Config,
    parent_query: str,
    report_type: str,
    cost_callback: callable = None,
) -> List[str]:"""
qp_new_5a_sig = """async def plan_research_outline(
    query: str,
    search_results: List[Dict[str, Any]],
    agent_role_prompt: str,
    cfg: Config,
    parent_query: str,
    report_type: str,
    cost_callback: callable = None,
    headers: Dict[str, Any] = None,
    websocket: Any = None,
) -> List[str]:"""
apply(qp_path, "patch_5a_sig_plan_outline", qp_old_5a_sig, qp_new_5a_sig)

qp_old_5a = """    sub_queries = await generate_sub_queries(
        query,
        parent_query,
        report_type,
        search_results,
        cfg,
        cost_callback
    )"""
qp_new_5a = """    sub_queries = await generate_sub_queries(
        query,
        parent_query,
        report_type,
        search_results,
        cfg,
        cost_callback,
        agent_role_prompt=agent_role_prompt,
        headers=headers,
        websocket=websocket,
    )"""
apply(qp_path, "patch_5a_plan_outline_agent_role", qp_old_5a, qp_new_5a)

qp_old_5b = """async def generate_sub_queries(
    query: str,
    parent_query: str,
    report_type: str,
    context: List[Dict[str, Any]],
    cfg: Config,
    cost_callback: callable = None
) -> List[str]:"""
qp_new_5b = """async def generate_sub_queries(
    query: str,
    parent_query: str,
    report_type: str,
    context: List[Dict[str, Any]],
    cfg: Config,
    cost_callback: callable = None,
    agent_role_prompt: str = None,
    headers: Dict[str, Any] = None,
    websocket: Any = None,
) -> List[str]:"""
apply(qp_path, "patch_5b_gen_sub_signature", qp_old_5b, qp_new_5b)

qp_old_5c = """    gen_queries_prompt = generate_search_queries_prompt(
        query,
        parent_query,
        report_type,
        max_iterations=cfg.max_iterations or 3,
        context=context
    )

    try:
        response = await create_chat_completion(
            model=cfg.strategic_llm_model,
            messages=[{"role": "user", "content": gen_queries_prompt}],"""
qp_new_5c = """    gen_queries_prompt = generate_search_queries_prompt(
        query,
        parent_query,
        report_type,
        max_iterations=cfg.max_iterations or 3,
        context=context
    )
    subquery_msgs = []
    role_content = (agent_role_prompt or '').strip()
    if role_content:
        subquery_msgs.append({"role": "system", "content": role_content})
    subquery_msgs.append({"role": "user", "content": gen_queries_prompt})

    try:
        response = await create_chat_completion(
            model=cfg.strategic_llm_model,
            messages=subquery_msgs,"""
apply(qp_path, "patch_5c_strategic_subquery_msgs", qp_old_5c, qp_new_5c)

qp_old_5d = """            messages=[{"role": "user", "content": gen_queries_prompt}],
                temperature=1,"""
qp_new_5d = """            messages=subquery_msgs,
                temperature=1,"""
apply(qp_path, "patch_5d_subquery_retry_1", qp_old_5d, qp_new_5d)

qp_old_5e = """            messages=[{"role": "user", "content": gen_queries_prompt}],
                temperature=cfg.temperature,"""
qp_new_5e = """            messages=subquery_msgs,
                temperature=cfg.temperature,"""
apply(qp_path, "patch_5e_subquery_retry_2", qp_old_5e, qp_new_5e)

qp_old_5f = "    return json_repair.loads(response)"
qp_new_5f = """    raw_sub_queries = json_repair.loads(response)
    if not isinstance(raw_sub_queries, list):
        raw_sub_queries = [raw_sub_queries] if raw_sub_queries else []

    # Rule C1 & C6 & D2: Deterministically discard CJK and Cyrillic subqueries, prepend pinned subqueries
    sub_queries = []
    _CJK_RE = re.compile(r"[\\u4e00-\\u9fff\\u3400-\\u4dbf\\u3000-\\u303f\\uff00-\\uffef\\uac00-\\ud7af]")
    _CYR_RE = re.compile(r"[\\u0400-\\u04ff]")
    dropped_c1 = 0
    for q in raw_sub_queries:
        if isinstance(q, str):
            q_clean = q.strip()
            if q_clean and not _CJK_RE.search(q_clean) and not _CYR_RE.search(q_clean):
                if q_clean not in sub_queries:
                    sub_queries.append(q_clean)
            else:
                dropped_c1 += 1
        else:
            dropped_c1 += 1

    pinned = (headers.get("pinned_subqueries") if headers else None) or []
    for p in pinned:
        if p and p not in sub_queries:
            sub_queries.insert(0, p)

    if len(sub_queries) < 3:
        target_q = parent_query or query or ""
        tokens = [t for t in re.findall(r"\\b[A-Za-z0-9_]+\\b", target_q) if not t.isdigit() and len(t) >= 2]
        t_str = " ".join(tokens) if tokens else "system architecture"
        fallbacks = [
            f"{t_str} documentation",
            f"{t_str} architecture internals",
            f"{t_str} implementation details",
        ]
        for fb in fallbacks:
            if fb not in sub_queries:
                sub_queries.append(fb)
            if len(sub_queries) >= 3:
                break

    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"c1_dropped_subqueries": dropped_c1})
        except Exception:
            pass

    return sub_queries"""
apply(qp_path, "patch_5f_c1_c6_filter_augment", qp_old_5f, qp_new_5f)

# 6. Patch ReportGenerator in writer.py to ensure headers and agent_role_prompt are passed
writer_path = "/usr/src/app/gpt_researcher/skills/writer.py"
writer_old = """        report_params = self.research_params.copy()
        report_params["context"] = context"""
writer_new = """        report_params = self.research_params.copy()
        report_params["agent_role_prompt"] = self.researcher.cfg.agent_role or self.researcher.role or report_params.get("agent_role_prompt")
        report_params["headers"] = self.researcher.headers
        report_params["context"] = context"""
apply(writer_path, "patch_6_writer_report_params", writer_old, writer_new)

# 7. Patch actions/report_generation.py:
#    - module-level import os
#    - inject report_instructions without truncation of directives
#    - budget context before prompt assembly based on OLLAMA_NUM_CTX * PROMPT_CONTEXT_SHARE * CHARS_PER_TOKEN (0.5 default)
#    - sync language
rg_path = "/usr/src/app/gpt_researcher/actions/report_generation.py"

rg_import_old = "import asyncio"
rg_import_new = "import asyncio\nimport os"
apply(rg_path, "patch_7_import_os", rg_import_old, rg_import_new)

rg_old_7a = """    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, context, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    else:
        content = f"{generate_prompt(query, context, report_source, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    try:"""
rg_new_7a = """    # Synchronize language based on user query and headers (E1/E3)
    req_lang = headers.get("language") if isinstance(headers, dict) else None
    if req_lang:
        cfg.language = req_lang
    else:
        cfg.language = getattr(cfg, "language", "english")

    # Budget enforced on context BEFORE prompt assembly; directives are never truncated
    _num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
    _ctx_share = float(os.environ.get("PROMPT_CONTEXT_SHARE", 0.5))
    _chars_per_tok = float(os.environ.get("CHARS_PER_TOKEN", 3.0))
    _max_ctx_chars = int(_num_ctx * _ctx_share * _chars_per_tok)
    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, context, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    else:
        content = f"{generate_prompt(query, context, report_source, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"

    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
    _closed_domain = (
        "\\n\\nSTRICT CLOSED-DOMAIN TECHNICAL GROUNDING RULES (MANDATORY):\\n"
        "1. Facts, registers, bits, hex addresses, numbers, and limits MUST be taken ONLY from the gathered sources/context. "
        "Do NOT invent or recall unconfirmed hardware registers, bits, or numbers from model parametric memory.\\n"
        "2. If specific register names, addresses, or metrics are not present in the gathered sources, explicitly write the canonical phrase: "
        "'Not stated in the collected sources'. Do not extrapolate or guess.\\n"
        "3. Translate all source quotes and technical statements into English.\\n"
        "4. Describe risks, failures, and concurrency issues ONLY if they are explicitly documented in the gathered sources "
        "(do NOT invent speculative unreferenced failure modes such as 'memory leaks').\\n"
        "5. Do NOT make unverified engineering claims or conclusions beyond what the gathered sources state."
    )
    if instructions:
        content = f"{content}\\n\\nCRITICAL ENGINEERING & REPORTING DIRECTIVES:\\n{instructions}\\n{_closed_domain}"
    else:
        content = f"{content}\\n{_closed_domain}"
    if not agent_role_prompt and isinstance(headers, dict):
        agent_role_prompt = headers.get("agent_role_prompt", "")
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
        except Exception:
            pass
    try:"""
apply(rg_path, "patch_7a_report_gen_context_and_directives", rg_old_7a, rg_new_7a)

rg_old_7b = """async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:"""
rg_new_7b = """async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:
    config.language = "english"
    _num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
    _ctx_share = float(os.environ.get("PROMPT_CONTEXT_SHARE", 0.5))
    _chars_per_tok = float(os.environ.get("CHARS_PER_TOKEN", 3.0))
    _max_ctx_chars = int(_num_ctx * _ctx_share * _chars_per_tok)
    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
        except Exception:
            pass"""
apply(rg_path, "patch_7b_intro_context_budget", rg_old_7b, rg_new_7b)

rg_old_7c = """async def write_conclusion(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:"""
rg_new_7c = """async def write_conclusion(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:
    config.language = "english"
    _num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
    _ctx_share = float(os.environ.get("PROMPT_CONTEXT_SHARE", 0.5))
    _chars_per_tok = float(os.environ.get("CHARS_PER_TOKEN", 3.0))
    _max_ctx_chars = int(_num_ctx * _ctx_share * _chars_per_tok)
    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]"""
apply(rg_path, "patch_7c_conclusion_context_budget", rg_old_7c, rg_new_7c)

# 8. Patch gpt_researcher/prompts.py to enforce anti-topology boundary in subtopic generation
# Note: add_marker=False so comment marker is NOT inserted into the prompt string literal!
prompts_path = "/usr/src/app/gpt_researcher/prompts.py"
prompts_old = """\"IMPORTANT!\":
- Every subtopic MUST be relevant to the main topic and provided research data ONLY!

{format_instructions}"""
prompts_new = """\"IMPORTANT!\":
- Every subtopic MUST be relevant to the main topic and provided research data ONLY!
- CRITICAL ARCHITECTURAL BOUNDARY (NO SYSTEM DESIGN / NO TOPOLOGY SYNTHESIS):
  * DO NOT create subtopics for overall system design, end-to-end integration topology, or arbitrary dataflow pipelines between nodes (e.g. connecting Edge layers to Consumers).
  * Each subtopic MUST focus on an ISOLATED component, its internal mechanics, proven throughput/latency ceilings, resource profiles, protocol overhead, or failure modes.
  * Prepare raw technical facts and boundaries for handoff to a downstream Architecture Agent.

{format_instructions}"""
apply(prompts_path, "patch_8_prompts_anti_topology", prompts_old, prompts_new, add_marker=False)

# 9. Patch server_utils.py to generate only Markdown (.md) report
su_old_9 = """async def generate_report_files(report: str, filename: str) -> Dict[str, str]:
    pdf_path = await write_md_to_pdf(report, filename)
    docx_path = await write_md_to_word(report, filename)
    md_path = await write_text_to_md(report, filename)
    return {"pdf": pdf_path, "docx": docx_path, "md": md_path}"""
su_new_9 = """async def generate_report_files(report: str, filename: str) -> Dict[str, str]:
    md_path = await write_text_to_md(report, filename)
    return {"md": md_path}"""
apply(su_path, "patch_9_markdown_only", su_old_9, su_new_9)

# 10. Patch CustomLogsHandler in server_utils.py to capture and accumulate all writer context (R5)
su_old_10 = """    async def send_json(self, data: Dict[str, Any]) -> None:
        \"\"\"Store log data and send to websocket\"\"\"
        # Send to websocket for real-time display
        if self.websocket:
            await self.websocket.send_json(data)
            
        # Read current log file
        with open(self.log_file, 'r') as f:
            log_data = json.load(f)
            
        # Update appropriate section based on data type
        if data.get('type') == 'logs':
            log_data['events'].append({
                "timestamp": datetime.now().isoformat(),
                "type": "event",
                "data": data
            })
        else:
            # Update content section for other types of data
            log_data['content'].update(data)
            
        # Save updated log file
        with open(self.log_file, 'w') as f:
            json.dump(log_data, f, indent=2)
        logger.debug(f"Log entry written to: {self.log_file}")"""

su_new_10 = """    async def send_json(self, data: Dict[str, Any]) -> None:
        \"\"\"Store log data and send to websocket\"\"\"
        # Read current log file
        with open(self.log_file, 'r') as f:
            log_data = json.load(f)
            
        # Update appropriate section based on data type
        if data.get('type') == 'logs':
            log_data['events'].append({
                "timestamp": datetime.now().isoformat(),
                "type": "event",
                "data": data
            })
            if self.websocket:
                await self.websocket.send_json(data)
        elif 'context' in data:
            current_ctx = log_data['content'].get('context') or []
            if isinstance(current_ctx, str):
                current_ctx = [current_ctx]
            new_ctx = data['context']
            if isinstance(new_ctx, list):
                for item in new_ctx:
                    if item not in current_ctx:
                        current_ctx.append(item)
            elif isinstance(new_ctx, str) and new_ctx not in current_ctx:
                current_ctx.append(new_ctx)
            log_data['content']['context'] = current_ctx
        else:
            # Update content section for other types of data
            log_data['content'].update(data)
            if self.websocket:
                await self.websocket.send_json(data)
            
        # Save updated log file
        with open(self.log_file, 'w') as f:
            json.dump(log_data, f, indent=2)
        logger.debug(f"Log entry written to: {self.log_file}")"""
apply(su_path, "patch_10_logs_handler_context_capture", su_old_10, su_new_10)

print("All patches successfully processed.")

