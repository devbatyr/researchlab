import os
import re

print("Starting researchlab backend patching...")

# 1. Patch server_utils.py (filename length fix for Cyrillic/UTF-8)
server_utils_path = "/usr/src/app/backend/server/server_utils.py"
if os.path.exists(server_utils_path):
    with open(server_utils_path, "r", encoding="utf-8") as f:
        su_content = f.read()

    old_s = 'truncated_task = task[:max_task_length] if len(task) > max_task_length else task\n    \n    # Reassemble and clean the filename\n    sanitized = f"{prefix}_{timestamp}_{truncated_task}"\n    return re.sub(r"[^\\w\\s-]", "", sanitized).strip()'
    new_s = 'task = re.sub(r"[^\\w\\s-]", "", task).strip()\n    while len(f"{prefix}_{timestamp}_{task}.docx".encode("utf-8")) > 160 and len(task) > 0:\n        task = task[:-1].strip()\n    return f"{prefix}_{timestamp}_{task}"'

    if old_s in su_content:
        su_content = su_content.replace(old_s, new_s)
        with open(server_utils_path, "w", encoding="utf-8") as f:
            f.write(su_content)
        print("server_utils.py successfully patched.")
    else:
        print("Warning: target string not found in server_utils.py, might be already patched.")

# 2. Patch GenericLLMProvider for Ollama num_ctx (default 32768)
provider_path = "/usr/src/app/gpt_researcher/llm_provider/generic/base.py"
if os.path.exists(provider_path):
    with open(provider_path, "r", encoding="utf-8") as f:
        p_content = f.read()

    old_ollama = 'llm = ChatOllama(base_url=os.environ["OLLAMA_BASE_URL"], **kwargs)'
    new_ollama = 'num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))\n            kwargs.setdefault("num_ctx", num_ctx)\n            llm = ChatOllama(base_url=os.environ["OLLAMA_BASE_URL"], **kwargs)'

    if old_ollama in p_content:
        p_content = p_content.replace(old_ollama, new_ollama)
        with open(provider_path, "w", encoding="utf-8") as f:
            f.write(p_content)
        print("llm_provider/generic/base.py successfully patched for Ollama num_ctx.")
    else:
        print("Warning: target string not found in base.py, might be already patched.")

# 3. Patch GPTResearcher agent.py to respect headers["agent_role_prompt"], headers["agent_name"], and auto-detect language
agent_path = "/usr/src/app/gpt_researcher/agent.py"
if os.path.exists(agent_path):
    with open(agent_path, "r", encoding="utf-8") as f:
        a_content = f.read()

    old_agent_init = '        self.headers = headers or {}\n        self.research_costs = 0.0'
    new_agent_init = '''        self.headers = headers or {}
        if self.headers and self.headers.get("agent_role_prompt"):
            if not self.agent or self.agent == "Default Agent":
                self.agent = self.headers.get("agent_name", self.agent)
            if not self.role:
                self.role = self.headers.get("agent_role_prompt", self.role)
        # Automatic language detection & sync with config
        req_lang = self.headers.get("language") if self.headers else None
        if req_lang:
            self.cfg.language = req_lang
        elif any("\\u0400" <= c <= "\\u04ff" for c in (self.query or "")) or any("\\u0400" <= c <= "\\u04ff" for c in (self.parent_query or "")):
            self.cfg.language = "russian"
        else:
            self.cfg.language = getattr(self.cfg, "language", "english")
        self.research_costs = 0.0'''

    if old_agent_init in a_content:
        a_content = a_content.replace(old_agent_init, new_agent_init)
        with open(agent_path, "w", encoding="utf-8") as f:
            f.write(a_content)
        print("gpt_researcher/agent.py successfully patched for custom role and language sync.")
    else:
        print("Warning: target string not found in agent.py, might be already patched.")

# 4. Patch ResearchConductor in researcher.py to inject subquery_guidance
researcher_skill_path = "/usr/src/app/gpt_researcher/skills/researcher.py"
if os.path.exists(researcher_skill_path):
    with open(researcher_skill_path, "r", encoding="utf-8") as f:
        rs_content = f.read()

    old_plan = '''        outline = await plan_research_outline(
            query=query,
            search_results=search_results,
            agent_role_prompt=self.researcher.role,
            cfg=self.researcher.cfg,
            parent_query=self.researcher.parent_query,
            report_type=self.researcher.report_type,
            cost_callback=self.researcher.add_costs,
        )'''

    new_plan = '''        role_prompt = self.researcher.role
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
        )'''

    if old_plan in rs_content:
        rs_content = rs_content.replace(old_plan, new_plan)
        with open(researcher_skill_path, "w", encoding="utf-8") as f:
            f.write(rs_content)
        print("skills/researcher.py successfully patched for subquery guidance.")
    else:
        print("Warning: target string not found in skills/researcher.py, might be already patched.")

# 5. Patch query_processing.py to pass role and subquery guidance to strategic LLM
query_proc_path = "/usr/src/app/gpt_researcher/actions/query_processing.py"
if os.path.exists(query_proc_path):
    with open(query_proc_path, "r", encoding="utf-8") as f:
        qp_content = f.read()

    old_plan_outline = '''    sub_queries = await generate_sub_queries(
        query,
        parent_query,
        report_type,
        search_results,
        cfg,
        cost_callback
    )'''

    new_plan_outline = '''    sub_queries = await generate_sub_queries(
        query,
        parent_query,
        report_type,
        search_results,
        cfg,
        cost_callback,
        agent_role_prompt=agent_role_prompt,
    )'''

    old_gen_sub = '''async def generate_sub_queries(
    query: str,
    parent_query: str,
    report_type: str,
    context: List[Dict[str, Any]],
    cfg: Config,
    cost_callback: callable = None
) -> List[str]:'''

    new_gen_sub = '''async def generate_sub_queries(
    query: str,
    parent_query: str,
    report_type: str,
    context: List[Dict[str, Any]],
    cfg: Config,
    cost_callback: callable = None,
    agent_role_prompt: str = None,
) -> List[str]:'''

    old_strategic_call = '''    gen_queries_prompt = generate_search_queries_prompt(
        query,
        parent_query,
        report_type,
        max_iterations=cfg.max_iterations or 3,
        context=context
    )

    try:
        response = await create_chat_completion(
            model=cfg.strategic_llm_model,
            messages=[{"role": "user", "content": gen_queries_prompt}],'''

    new_strategic_call = '''    gen_queries_prompt = generate_search_queries_prompt(
        query,
        parent_query,
        report_type,
        max_iterations=cfg.max_iterations or 3,
        context=context
    )
    subquery_msgs = []
    if agent_role_prompt:
        subquery_msgs.append({"role": "system", "content": agent_role_prompt})
    subquery_msgs.append({"role": "user", "content": gen_queries_prompt})

    try:
        response = await create_chat_completion(
            model=cfg.strategic_llm_model,
            messages=subquery_msgs,'''

    old_retry_1 = 'messages=[{"role": "user", "content": gen_queries_prompt}],\n                temperature=1,'
    new_retry_1 = 'messages=subquery_msgs,\n                temperature=1,'

    old_retry_2 = 'messages=[{"role": "user", "content": gen_queries_prompt}],\n                temperature=cfg.temperature,'
    new_retry_2 = 'messages=subquery_msgs,\n                temperature=cfg.temperature,'

    modified = False
    if old_plan_outline in qp_content:
        qp_content = qp_content.replace(old_plan_outline, new_plan_outline)
        modified = True
    if old_gen_sub in qp_content:
        qp_content = qp_content.replace(old_gen_sub, new_gen_sub)
        modified = True
    if old_strategic_call in qp_content:
        qp_content = qp_content.replace(old_strategic_call, new_strategic_call)
        modified = True
    if old_retry_1 in qp_content:
        qp_content = qp_content.replace(old_retry_1, new_retry_1)
        modified = True
    if old_retry_2 in qp_content:
        qp_content = qp_content.replace(old_retry_2, new_retry_2)
        modified = True

    if modified:
        with open(query_proc_path, "w", encoding="utf-8") as f:
            f.write(qp_content)
        print("actions/query_processing.py successfully patched.")
    else:
        print("Warning: target strings not found in actions/query_processing.py, might be already patched.")

# 6. Patch ReportGenerator in writer.py to ensure headers and agent_role_prompt are passed
writer_path = "/usr/src/app/gpt_researcher/skills/writer.py"
if os.path.exists(writer_path):
    with open(writer_path, "r", encoding="utf-8") as f:
        w_content = f.read()

    old_write_report = '''        report_params = self.research_params.copy()
        report_params["context"] = context'''

    new_write_report = '''        report_params = self.research_params.copy()
        report_params["agent_role_prompt"] = self.researcher.cfg.agent_role or self.researcher.role or report_params.get("agent_role_prompt")
        report_params["headers"] = self.researcher.headers
        report_params["context"] = context'''

    if old_write_report in w_content:
        w_content = w_content.replace(old_write_report, new_write_report)
        with open(writer_path, "w", encoding="utf-8") as f:
            f.write(w_content)
        print("skills/writer.py successfully patched.")
    else:
        print("Warning: target string not found in skills/writer.py, might be already patched.")

# 7. Patch actions/report_generation.py to inject report_instructions, sync language, and protect context size
report_gen_path = "/usr/src/app/gpt_researcher/actions/report_generation.py"
if os.path.exists(report_gen_path):
    with open(report_gen_path, "r", encoding="utf-8") as f:
        rg_content = f.read()

    old_rg_block = '''    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, context, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    else:
        content = f"{generate_prompt(query, context, report_source, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    try:'''

    new_rg_block = '''    # Synchronize language based on user query and headers
    req_lang = headers.get("language") if isinstance(headers, dict) else None
    if req_lang:
        cfg.language = req_lang
    elif any("\\u0400" <= c <= "\\u04ff" for c in (query or "")) or any("\\u0400" <= c <= "\\u04ff" for c in (main_topic or "")):
        cfg.language = "russian"
    else:
        cfg.language = getattr(cfg, "language", "english")

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, context, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    else:
        content = f"{generate_prompt(query, context, report_source, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"

    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
    if instructions:
        content = f"{content}\\n\\nCRITICAL ENGINEERING & REPORTING DIRECTIVES:\\n{instructions}"
    if not agent_role_prompt and isinstance(headers, dict):
        agent_role_prompt = headers.get("agent_role_prompt", "")
    if isinstance(content, str) and len(content) > 100000:
        content = content[:100000]
    try:'''

    old_intro_fn = '''async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:'''

    new_intro_fn = '''async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:
    if any("\\u0400" <= c <= "\\u04ff" for c in (query or "")):
        config.language = "russian"
    if isinstance(context, str) and len(context) > 80000:
        context = context[:80000]'''

    old_concl_fn = '''async def write_conclusion(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:'''

    new_concl_fn = '''async def write_conclusion(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:
    if any("\\u0400" <= c <= "\\u04ff" for c in (query or "")):
        config.language = "russian"
    if isinstance(context, str) and len(context) > 80000:
        context = context[:80000]'''

    rg_modified = False
    if old_rg_block in rg_content:
        rg_content = rg_content.replace(old_rg_block, new_rg_block)
        rg_modified = True
    if old_intro_fn in rg_content:
        rg_content = rg_content.replace(old_intro_fn, new_intro_fn)
        rg_modified = True
    if old_concl_fn in rg_content:
        rg_content = rg_content.replace(old_concl_fn, new_concl_fn)
        rg_modified = True

    if rg_modified:
        with open(report_gen_path, "w", encoding="utf-8") as f:
            f.write(rg_content)
        print("actions/report_generation.py successfully patched.")
    else:
        print("Warning: target strings not found in actions/report_generation.py, might be already patched.")

# 8. Patch gpt_researcher/prompts.py to enforce anti-topology boundary in subtopic generation
prompts_path = "/usr/src/app/gpt_researcher/prompts.py"
if os.path.exists(prompts_path):
    with open(prompts_path, "r", encoding="utf-8") as f:
        p_content = f.read()

    old_subtopics_block = '''"IMPORTANT!":
- Every subtopic MUST be relevant to the main topic and provided research data ONLY!

{format_instructions}'''

    new_subtopics_block = '''"IMPORTANT!":
- Every subtopic MUST be relevant to the main topic and provided research data ONLY!
- CRITICAL ARCHITECTURAL BOUNDARY (NO SYSTEM DESIGN / NO TOPOLOGY SYNTHESIS):
  * DO NOT create subtopics for overall system design, end-to-end integration topology, or arbitrary dataflow pipelines between nodes (e.g. connecting Edge layers to Consumers).
  * Each subtopic MUST focus on an ISOLATED component, its internal mechanics, proven throughput/latency ceilings, resource profiles, protocol overhead, or failure modes.
  * Prepare raw technical facts and boundaries for handoff to a downstream Architecture Agent.

{format_instructions}'''

    if old_subtopics_block in p_content:
        p_content = p_content.replace(old_subtopics_block, new_subtopics_block)
        with open(prompts_path, "w", encoding="utf-8") as f:
            f.write(p_content)
        print("gpt_researcher/prompts.py successfully patched for anti-topology subtopic planning.")
    else:
        print("Warning: target string not found in gpt_researcher/prompts.py, might be already patched.")

print("All patches processed.")
