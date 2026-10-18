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

# 2b. Pass `think` (by the kind of the call, OLLAMA_THINK_CALLS) to every Ollama call and retry once with think=False on empty content.
#     Ollama is detected by isinstance(self.llm, ChatOllama); `_RETRY_REASON` comes from helper block 11a.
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

base_new_2b = """    def _is_ollama(self):
        # from_provider() builds the wrapper with cls(llm) and never sets self.provider, so detect the model class;
        # the tracer (11b) may have rebound self.llm to a RunnableBinding, hence the .bound unwrapping
        try:
            from langchain_ollama import ChatOllama
        except Exception:
            return False
        llm = self.llm
        for _ in range(4):
            if llm is None:
                return False
            if isinstance(llm, ChatOllama):
                return True
            llm = getattr(llm, "bound", None)
        return False

    async def _retry_once(self, messages, reason):
        # one repeat with think=False (same temperature), recorded as its own llm_calls entry with retry_reason=reason
        import logging
        logging.getLogger("gpt_researcher").warning(
            "Ollama answer needs a repeat (%s). Retrying once with think=False...", reason
        )
        token = _RETRY_REASON.set(reason)
        try:
            out = await self.llm.ainvoke(messages, think=False)
        finally:
            _RETRY_REASON.reset(token)
        return out.content if isinstance(out.content, str) else ""

    def _after_degenerate(self, first, retry):
        # first: cleaned text of the degenerate attempt; retry: raw text of the repeat
        cut = degenerate_cut(retry)
        if cut is None:
            return retry
        import logging
        logging.getLogger("gpt_researcher").warning(
            "Ollama repeat is degenerate too; returning the longer of the two cleaned texts"
        )
        cleaned = retry[:cut].rstrip()
        return cleaned if len(cleaned) >= len(first) else first

    async def get_chat_response(self, messages, stream, websocket=None):
        is_ollama = self._is_ollama()
        call_kwargs = {}
        if is_ollama:
            # MP-33: think / num_predict by the kind of the call (OLLAMA_THINK_CALLS), not by one global flag
            _kind = call_kind(_LLM_KIND.get())
            call_kwargs["think"] = think_for(_kind)
            if call_kwargs["think"] and num_predict_for(_kind):
                call_kwargs["options"] = ollama_options(self.llm, num_predict_for(_kind))

        if not stream:
            output = await self.llm.ainvoke(messages, **call_kwargs)
            content = output.content
            if is_ollama and isinstance(content, str):
                if not content.strip():
                    content = await self._retry_once(messages, "empty_content")
                else:
                    cut = degenerate_cut(content)
                    if cut is not None:
                        first = content[:cut].rstrip()
                        content = self._after_degenerate(first, await self._retry_once(messages, "degenerate_loop"))
            return content
        else:
            return await self.stream_response(messages, websocket, call_kwargs=call_kwargs)

    async def stream_response(self, messages, websocket=None, call_kwargs: dict = None):
        paragraph = ""
        response = ""
        call_kwargs = call_kwargs or {}
        is_ollama = self._is_ollama()
        degenerate_at = None
        checked = 0

        stream = self.llm.astream(messages, **call_kwargs)
        try:
            async for chunk in stream:
                content = chunk.content
                if content is not None:
                    response += content
                    paragraph += content
                    if is_ollama:
                        if len(response) > _DEGEN_HARD_CAP:
                            degenerate_at = _DEGEN_HARD_CAP
                            break
                        if len(response) - checked >= 200:
                            checked = len(response)
                            cut = degenerate_cut(response)  # whole answer: a block of 4 long lines needs > 4000 chars
                            if cut is not None:
                                degenerate_at = cut
                                break
                    if "\\n" in paragraph:
                        await self._send_output(paragraph, websocket)
                        paragraph = ""
        finally:
            if degenerate_at is not None and hasattr(stream, "aclose"):
                await stream.aclose()  # stop the generation on the Ollama side

        if degenerate_at is not None:
            # degenerate tail: drop it, repeat once; the unsent paragraph belongs to the dropped tail
            first = response[:degenerate_at].rstrip()
            response = self._after_degenerate(first, await self._retry_once(messages, "degenerate_loop"))
            if response and websocket:
                await self._send_output(response, websocket)
            return response

        if paragraph:
            await self._send_output(paragraph, websocket)

        # Empty content (reasoning ate the output): one retry with think=False, recorded as its own llm_calls entry
        if not response.strip() and is_ollama:
            response = await self._retry_once(messages, "empty_content")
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

# 4d. Patch document.py to use TextLoader for Markdown files to preserve headers and tables (P32)
doc_path = "/usr/src/app/gpt_researcher/document/document.py"
doc_old_md = '"md": UnstructuredMarkdownLoader(file_path),'
doc_new_md = '"md": TextLoader(file_path, encoding="utf-8"),'
apply(doc_path, "patch_4d_p32_document_loader_md", doc_old_md, doc_new_md)

# 4e. Patch researcher.py for local document search without repetition/shuffling (P32)
res_old_local_call = """        elif self.researcher.report_source == ReportSource.Local.value:
            self.logger.info("Using local search")
            document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            self.logger.info(f"Loaded {len(document_data)} documents")
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)

            research_data = await self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains)"""

res_new_local_call = """        elif self.researcher.report_source == ReportSource.Local.value:
            self.logger.info("Using local search")
            from ..researchlab_pdf import doc_source as _doc_source  # MP-62: the files of the run (headers.document_files)
            document_data = await DocumentLoader(_doc_source(self.researcher.headers, self.researcher.cfg.doc_path)).load()
            self.logger.info(f"Loaded {len(document_data)} documents")
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)

            research_data = await self._get_context_from_local_documents(document_data)"""
apply(researcher_path, "patch_4e_p32_local_call", res_old_local_call, res_new_local_call)

# 4f. Add _get_context_from_local_documents method to ResearchConductor (P32)
res_old_anchor = """        return context

    async def _get_context_by_web_search(self, query, scraped_data: list | None = None, query_domains: list | None = None):"""

res_new_local_method = '''        return context

    async def _get_context_from_local_documents(self, document_data: list, budget_chars: int | None = None) -> str:
        """Process local documents: if within budget, pass whole in original order;
        otherwise, slice by markdown headers with breadcrumbs and deduplicate (P32).
        """
        _num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
        _ctx_share = float(os.environ.get("PROMPT_CONTEXT_SHARE", 0.5))
        _chars_per_tok = float(os.environ.get("CHARS_PER_TOKEN", 3.0))
        max_ctx_chars = budget_chars or int(_num_ctx * _ctx_share * _chars_per_tok)  # MP-61: hybrid gives the documents their share

        total_chars = sum(len(d.get("raw_content", "")) for d in document_data)
        self.logger.info(f"Local documents total size: {total_chars} chars, budget: {max_ctx_chars} chars")

        # Case 1: Document fits within context budget -> pass whole in original order
        if total_chars <= max_ctx_chars:
            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "subqueries",
                    f"🗂️ Processing local documents ({total_chars} chars)...",
                    self.researcher.websocket,
                    True,
                    [self.researcher.query],
                )
                await stream_output(
                    "logs",
                    "fetching_query_content",
                    f"📚 Ingested entire document context without chunking or truncation.",
                    self.researcher.websocket,
                )
            docs_formatted = []
            for d in document_data:
                url = d.get("url", "local_doc")
                content = d.get("raw_content", "").strip()
                docs_formatted.append(f"Source: {url}\\nContent:\\n{content}")
            return "\\n\\n".join(docs_formatted)

        # Case 2: Document exceeds budget -> MP-60 (researchlab_pdf.py): sections (PDF outline, headings or Markdown), chunks of at most
        # 1000 characters with breadcrumbs, selection by the embeddings of the sub-queries (threshold, whole chunks in the budget);
        # an empty selection is an empty context (never the start of the document)
        from ..researchlab_pdf import local_context as _local_context
        sub_queries = await self.plan_research(self.researcher.query, self.researcher.query_domains)
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "subqueries",
                f"🗂️ Conducting local research based on queries: {sub_queries}...",
                self.researcher.websocket,
                True,
                sub_queries,
            )
        text, local_stats = await _local_context(document_data, sub_queries, self.researcher.memory.get_embeddings(), max_ctx_chars)
        if self.researcher.websocket and hasattr(self.researcher.websocket, "send_json"):
            try:
                await self.researcher.websocket.send_json({"context_stats": {"kind": "local_docs", "label": self.researcher.query, "local_docs": local_stats}})
            except Exception:
                pass
        return text

    async def _get_context_by_web_search(self, query, scraped_data: list | None = None, query_domains: list | None = None):'''
apply(researcher_path, "patch_4f_p32_local_method", res_old_anchor, res_new_local_method)

# 4i. MP-61: report_source=hybrid - the documents first (their own share of the budget, LOCAL_DOCS_BUDGET_SHARE), then the web in the rest
res_old_hybrid = """        elif self.researcher.report_source == ReportSource.Hybrid.value:
            if self.researcher.document_urls:
                document_data = await OnlineDocumentLoader(self.researcher.document_urls).load()
            else:
                document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)
            docs_context = await self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains)
            web_context = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
            research_data = f"Context from local documents: {docs_context}\\n\\nContext from web sources: {web_context}"
"""
res_new_hybrid = """        elif self.researcher.report_source == ReportSource.Hybrid.value:
            # MP-61: the documents go first in the context (their numbers come first), with their share of the budget; the web follows
            from ..researchlab_pdf import docs_budget as _docs_budget, doc_source as _doc_source  # MP-62: the files of the run
            try:
                if self.researcher.document_urls:
                    document_data = await OnlineDocumentLoader(self.researcher.document_urls).load()
                else:
                    document_data = await DocumentLoader(_doc_source(self.researcher.headers, self.researcher.cfg.doc_path)).load()
            except Exception as e:  # no documents in the folder: the report is the web only
                self.logger.info(f"No local documents for the hybrid report: {e}")
                document_data = []
            if self.researcher.vector_store and document_data:
                self.researcher.vector_store.load(document_data)
            _num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", 32768))
            _total = int(_num_ctx * float(os.environ.get("PROMPT_CONTEXT_SHARE", 0.5)) * float(os.environ.get("CHARS_PER_TOKEN", 3.0)))
            docs_context = await self._get_context_from_local_documents(document_data, _docs_budget(_total)) if document_data else ""
            web_context = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
            if isinstance(web_context, list):
                web_context = " ".join(str(x) for x in web_context)
            research_data = "\\n\\n".join(part for part in [docs_context, web_context] if part)
"""
apply(researcher_path, "patch_4i_hybrid_branch", res_old_hybrid, res_new_hybrid)

# 4g. MP-60: the document loader keeps the path of a file (the sections of a PDF are read from the file by PyMuPDF)
doc_old_path = """                        "url": os.path.basename(page.metadata['source'])
                    })"""
doc_new_path = """                        "url": os.path.basename(page.metadata['source']),
                        "path": page.metadata['source']
                    })"""
apply(doc_path, "patch_4g_document_loader_path", doc_old_path, doc_new_path)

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
    # MP-32: target length follows the size of the context that is really sent (local documents: the document text)
    _ctx_chars = len(context) if isinstance(context, str) else sum(len(str(c)) for c in (context or []))
    _total_words = _researchlab_total_words(_ctx_chars)

    # MP-20: sources get run-wide numbers [1..n] (first appearance); the model sees `[n] Source: <url>` headers
    _src_registry = _researchlab_registry(websocket)
    _numbered_ctx = _researchlab_number_sources(context, _src_registry)

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, _numbered_ctx, report_format=cfg.report_format, tone=tone, total_words=_total_words, language=cfg.language)}"
    else:
        content = f"{generate_prompt(query, _numbered_ctx, report_source, report_format=cfg.report_format, tone=tone, total_words=_total_words, language=cfg.language)}"

    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
    instructions, _grounding_block = _researchlab_directives(instructions, report_type)
    _closed_domain = (
        "\\n\\nGrounding rules:\\n"
        "1. Facts, registers, bits, hex addresses, numbers, and limits must be taken only from the gathered sources/context; "
        "never from model memory.\\n"
        "2. If they are not present in the gathered sources, write the canonical phrase: "
        "'Not stated in the collected sources'. Do not extrapolate or guess."
    )
    if not _grounding_block:
        _closed_domain = ""
    if instructions:
        content = f"{content}\\n\\nReporting directives:\\n{instructions}\\n{_closed_domain}"
    else:
        content = f"{content}\\n{_closed_domain}"
    _checklist = _researchlab_checklist(report_type)
    if _checklist:
        content = f"{content}\\n\\n{_checklist}"
    if not agent_role_prompt and isinstance(headers, dict):
        agent_role_prompt = headers.get("agent_role_prompt", "")
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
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
    _src_registry = _researchlab_registry(websocket)
    _numbered_ctx = _researchlab_number_sources(context, _src_registry)
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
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
- Each subtopic covers one isolated component: its internal mechanics, limits, resource profile, or failure modes. Do not create subtopics about overall system design or integration between components.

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

# 11. MP-03: trace every LLM call into trace.json -> content.llm_calls[].
#     The caller sets the call kind through a contextvar (decorator), the provider and the direct LangChain
#     chain of construct_subtopics attach a callback that reads timing and Ollama response_metadata. Records go to the
#     CustomLogsHandler of the run (contextvar set in its __init__) through its existing send_json path.
#     Tracing never changes a prompt and never raises: every step is wrapped in try/except with a log line.

# 11a. helpers in llm_provider/generic/base.py
base_old_11a = "class GenericLLMProvider:\n"
base_new_11a = r'''import contextvars as _cv
import functools as _ft
import os as _os
import logging as _logging
import time as _time
from datetime import datetime as _dt
from datetime import timezone as _tz

from langchain_core.callbacks import BaseCallbackHandler as _BaseCb

_LLM_KIND = _cv.ContextVar("researchlab_llm_kind", default="other")
_TRACE_SINK = _cv.ContextVar("researchlab_trace_sink", default=None)
_TRACE_HANDLERS = _cv.ContextVar("researchlab_trace_handlers", default=None)
_RETRY_REASON = _cv.ContextVar("researchlab_retry_reason", default=None)

# MP-33: the kind of a call decides `think`, `num_predict` and the temperature. The kind is the one the patches set (decorator llm_kind, contextvar
# _LLM_KIND), mapped to subqueries / subtopics / facts / writer / other. OLLAMA_THINK no longer decides.
_CALL_KINDS = {"subqueries": "subqueries", "subtopics": "subtopics", "fact_sheet": "facts", "report": "writer", "subtopic_report": "writer",
               "introduction": "writer", "conclusion": "writer", "draft_titles": "writer"}
_NUM_PREDICT_DEFAULTS = {"subqueries": 1500, "subtopics": 1500, "facts": 8000}  # only for a call with think=true: the reasoning counts in it
_TEMPERATURE_DEFAULTS = {"subqueries": 0.3, "subtopics": 0.3, "facts": 0.1, "writer": 0.35}


def call_kind(kind):
    return _CALL_KINDS.get(kind, "other")


def think_for(kind):
    """think=true only for the kinds of OLLAMA_THINK_CALLS (default subqueries,subtopics); the writer never thinks."""
    if kind == "writer":
        return False
    raw = _os.environ.get("OLLAMA_THINK_CALLS", "subqueries,subtopics")
    return kind in {x.strip() for x in raw.split(",") if x.strip()}


def num_predict_for(kind):
    raw = _os.environ.get("OLLAMA_NUM_PREDICT_" + str(kind).upper())
    try:
        return int(raw) if raw not in (None, "") else _NUM_PREDICT_DEFAULTS.get(kind)
    except ValueError:
        return _NUM_PREDICT_DEFAULTS.get(kind)


_OLLAMA_OPTIONS = ("mirostat", "mirostat_eta", "mirostat_tau", "num_ctx", "num_gpu", "num_thread", "num_predict", "repeat_last_n", "repeat_penalty",
                   "temperature", "seed", "stop", "tfs_z", "top_k", "top_p")


def ollama_options(llm, num_predict):
    """The `options` of a ChatOllama call with the limit of this call. langchain-ollama 0.2.3 hands an unknown call kwarg (`num_predict=`) to
    the Ollama client, which rejects it; `options=` replaces the whole dict, so it is rebuilt from the model's own fields."""
    base = llm
    for _ in range(4):
        if base is None or hasattr(base, "num_ctx"):
            break
        base = getattr(base, "bound", None)
    opts = {n: getattr(base, n, None) for n in _OLLAMA_OPTIONS}
    opts["num_predict"] = num_predict
    return opts


def temperature_for(kind):
    raw = _os.environ.get("TEMPERATURE_" + str(kind).upper())
    try:
        return float(raw) if raw not in (None, "") else _TEMPERATURE_DEFAULTS.get(kind)
    except ValueError:
        return _TEMPERATURE_DEFAULTS.get(kind)


_trace_log = _logging.getLogger("researchlab.trace")


def kind_by_report_type(args, kwargs):
    rt = kwargs.get("report_type")
    if rt is None and len(args) > 3:
        rt = args[3]
    return "subtopic_report" if rt == "subtopic_report" else "report"


def _messages_chars(messages):
    total = 0
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else getattr(m, "content", "")
        total += len(c) if isinstance(c, str) else len(str(c))
    return total


class _TraceCallback(_BaseCb):
    raise_error = False

    def __init__(self, kind, llm):
        self.kind = kind
        self.llm = llm
        self.records = []
        self._open = None

    def on_chat_model_start(self, serialized, messages, **kwargs):
        try:
            flat = [m for batch in messages for m in batch]
            self._open = {
                "t0": _time.monotonic(),
                "started_at": _dt.now(_tz.utc).isoformat(timespec="seconds"),
                "prompt_chars": _messages_chars(flat),
                "params": kwargs.get("invocation_params") or {},
                "retry_reason": _RETRY_REASON.get(),
            }
        except Exception as e:
            _trace_log.warning("llm trace: start failed: %r", e)

    def on_llm_end(self, response, **kwargs):
        try:
            meta, text = {}, ""
            if response.generations and response.generations[0]:
                gen = response.generations[0][0]
                meta = dict(getattr(getattr(gen, "message", None), "response_metadata", None) or {})
                text = getattr(gen, "text", "") or ""
            self._close(text, meta, None)
        except Exception as e:
            _trace_log.warning("llm trace: end failed: %r", e)

    def on_llm_error(self, error, **kwargs):
        try:
            self._close("", {}, repr(error)[:300])
        except Exception as e:
            _trace_log.warning("llm trace: error hook failed: %r", e)

    def _close(self, text, meta, error):
        opened, self._open = self._open, None
        if opened is None:
            return
        rec = {
            "kind": self.kind,
            "model": getattr(self.llm, "model", None),
            "prompt_chars": opened["prompt_chars"],
            "response_chars": len(text),
            "duration_s": round(_time.monotonic() - opened["t0"], 3),
            "prompt_eval_count": meta.get("prompt_eval_count"),
            "eval_count": meta.get("eval_count"),
            "call_kind": call_kind(self.kind),
            "think": opened["params"].get("think"),
            "num_predict": (opened["params"].get("options") or {}).get("num_predict", getattr(self.llm, "num_predict", None)),
            "retry_reason": opened["retry_reason"],
            "temperature": getattr(self.llm, "temperature", None),
            "num_ctx": getattr(self.llm, "num_ctx", None),
            "started_at": opened["started_at"],
        }
        if error:
            rec["error"] = error
        self.records.append(rec)


async def _flush(handlers):
    sink = _TRACE_SINK.get()
    for h in handlers or []:
        try:
            if sink is not None and h.records:
                await sink.send_json({"llm_calls": list(h.records)})
        except Exception as e:
            _trace_log.warning("llm trace: write failed: %r", e)
        h.records.clear()


def llm_kind(kind):
    def deco(fn):
        @_ft.wraps(fn)
        async def wrapper(*args, **kwargs):
            try:
                k = kind(args, kwargs) if callable(kind) else kind
            except Exception:
                k = "other"
            t_kind = _LLM_KIND.set(k)
            t_handlers = _TRACE_HANDLERS.set([])
            try:
                return await fn(*args, **kwargs)
            finally:
                handlers = _TRACE_HANDLERS.get()
                _LLM_KIND.reset(t_kind)
                _TRACE_HANDLERS.reset(t_handlers)
                await _flush(handlers)
        return wrapper
    return deco


def trace_model(llm):
    try:
        h = _TraceCallback(_LLM_KIND.get(), llm)
        handlers = _TRACE_HANDLERS.get()
        if handlers is not None:
            handlers.append(h)
        return llm.with_config(callbacks=[h])
    except Exception as e:
        _trace_log.warning("llm trace: bind failed: %r", e)
        return llm


class GenericLLMProvider:
'''
apply(base_path, "patch_11a_llm_trace_helpers", base_old_11a, base_new_11a)

# 11b. wrap GenericLLMProvider.get_chat_response (patch 2b's retry goes through the same bound llm: its own record)
base_old_11b = "def _check_pkg(pkg: str) -> None:"
base_new_11b = r'''_orig_get_chat_response = GenericLLMProvider.get_chat_response


async def _traced_get_chat_response(self, messages, stream, websocket=None):
    try:
        base_llm = self.llm
        handler = _TraceCallback(_LLM_KIND.get(), base_llm)
        self.llm = base_llm.with_config(callbacks=[handler])
    except Exception as e:
        _trace_log.warning("llm trace: bind failed: %r", e)
        return await _orig_get_chat_response(self, messages, stream, websocket)
    try:
        return await _orig_get_chat_response(self, messages, stream, websocket)
    finally:
        self.llm = base_llm
        await _flush([handler])


GenericLLMProvider.get_chat_response = _traced_get_chat_response


def _check_pkg(pkg: str) -> None:'''
apply(base_path, "patch_11b_llm_trace_provider", base_old_11b, base_new_11b)

# 11c. kinds for the callers that go through create_chat_completion
_kind_import = "from ..llm_provider.generic.base import llm_kind as _llm_kind, temperature_for as _temperature_for"
apply(qp_path, "patch_11c_kind_subqueries", "async def generate_sub_queries(",
      f'{_kind_import}\n\n\n@_llm_kind("subqueries")\nasync def generate_sub_queries(')
apply(rg_path, "patch_11d_kind_import", "from ..utils.enum import Tone",
      "from ..utils.enum import Tone\n"
      "from ..llm_provider.generic.base import llm_kind as _llm_kind, kind_by_report_type as _kind_by_report_type, temperature_for as _temperature_for")
apply(rg_path, "patch_11e_kind_introduction", "async def write_report_introduction(",
      '@_llm_kind("introduction")\nasync def write_report_introduction(')
apply(rg_path, "patch_11f_kind_conclusion", "async def write_conclusion(",
      '@_llm_kind("conclusion")\nasync def write_conclusion(')
apply(rg_path, "patch_11g_kind_draft_titles", "async def generate_draft_section_titles(",
      '@_llm_kind("draft_titles")\nasync def generate_draft_section_titles(')
apply(rg_path, "patch_11h_kind_report", "async def generate_report(",
      "@_llm_kind(_kind_by_report_type)\nasync def generate_report(")

# 11i. construct_subtopics calls a LangChain chain directly (not via get_chat_response): trace it too
llm_path = "/usr/src/app/gpt_researcher/utils/llm.py"
apply(llm_path, "patch_11i_subtopics_import", "from .validators import Subtopics",
      "from .validators import Subtopics\n"
      "from ..llm_provider.generic.base import llm_kind as _llm_kind, trace_model as _trace_model, temperature_for as _temperature_for")
apply(llm_path, "patch_11j_subtopics_kind", "async def construct_subtopics(",
      '@_llm_kind("subtopics")\nasync def construct_subtopics(')
apply(llm_path, "patch_11k_subtopics_model", "        model = provider.llm",
      "        model = _trace_model(provider.llm)")

# 11l. CustomLogsHandler: remember the handler of the run for the tracer and accumulate content.llm_calls
apply(su_path, "patch_11l_sink_register", "        self.timestamp = datetime.now().isoformat()",
      "        self.timestamp = datetime.now().isoformat()\n"
      "        try:\n"
      "            from gpt_researcher.llm_provider.generic.base import _TRACE_SINK\n"
      "            _TRACE_SINK.set(self)\n"
      "        except Exception as _e:\n"
      "            logger.warning(f\"llm trace: sink registration failed: {_e!r}\")")
su_old_11m = """        else:
            # Update content section for other types of data
            log_data['content'].update(data)
            if self.websocket:
                await self.websocket.send_json(data)"""
su_new_11m = """        elif 'llm_calls' in data:
            calls = log_data['content'].get('llm_calls') or []
            calls.extend(data['llm_calls'])
            log_data['content']['llm_calls'] = calls
        else:
            # Update content section for other types of data
            log_data['content'].update(data)
            if self.websocket:
                await self.websocket.send_json(data)"""
apply(su_path, "patch_11m_llm_calls_branch", su_old_11m, su_new_11m)

# 12. PU-1.5: upstream report prompts (research_report, subtopic_report, outline) - one citation scheme, no APA/author/date,
#     no "own opinion" for Objective, no career line, target length instead of "at least N words / as long as you can".
#     add_marker=False: the anchors sit inside string literals.
prompts_old_12a = r'''    reference_prompt = ""
    if report_source == ReportSource.Web.value:
        reference_prompt = f"""
You MUST write all used source urls at the end of the report as references, and make sure to not add duplicated sources, but only one reference for each.
Every url should be hyperlinked: [url website](url)
Additionally, you MUST include hyperlinks to the relevant URLs wherever they are referenced in the report: 

eg: Author, A. A. (Year, Month Date). Title of web page. Website Name. [url website](url)
"""
    else:
        reference_prompt = f"""
You MUST write all used source document names at the end of the report as references, and make sure to not add duplicated sources, but only one reference for each."
"""

    tone_prompt = f"Write the report in a {tone.value} tone." if tone else ""

    return f"""
Information: "{context}"
---
Using the above information, answer the following query or task: "{question}" in a detailed report --
The report should focus on the answer to the query, should be well structured, informative, 
in-depth, and comprehensive, with facts and numbers if available and at least {total_words} words.
You should strive to write the report as long as you can using all relevant and necessary information provided.

Please follow all of the following guidelines in your report:
- You MUST determine your own concrete and valid opinion based on the given information. Do NOT defer to general and meaningless conclusions.
- You MUST write the report with markdown syntax and {report_format} format.
- You MUST prioritize the relevance, reliability, and significance of the sources you use. Choose trusted sources over less reliable ones.
- You must also prioritize new articles over older articles if the source can be trusted.
- Use in-text citation references in {report_format} format and make it with markdown hyperlink placed at the end of the sentence or paragraph that references them like this: ([in-text citation](url)).
- Don't forget to add a reference list at the end of the report in {report_format} format and full url links without hyperlinks.
- {reference_prompt}
- {tone_prompt}

You MUST write the report in the following language: {language}.
Please do your best, this is very important to my career.
Assume that the current date is {date.today()}.
"""
'''
prompts_new_12a = r'''    reference_prompt = f"""
Cite as [n] right after the fact, where n is the number in the source header; for several sources write [2][5]. Do not write a reference list or a "References" section; it is generated automatically.
Do NOT invent authors, publication dates, years, titles or URLs.
"""

    tone_prompt = f"Write the report in a {tone.value} tone." if tone else ""
    if tone is not None and getattr(tone, "name", "") == "Objective":
        stance_prompt = "State only what the sources say. Do NOT add your own evaluations, rankings or recommendations."
    else:
        stance_prompt = "Draw a concrete conclusion when the sources support it, and say what is unknown when they do not. Do NOT defer to general and meaningless conclusions."

    return f"""
<sources>
{context}
</sources>

Using only the sources above, answer the following query or task: "{question}" in a detailed report --
The report should focus on the answer to the query, should be well structured, informative and in-depth, with facts and numbers where the sources provide them.
Target ≈ {total_words} words. Stop when the sources are exhausted; never pad the report to reach the target.

Suggested structure (the headings are a default; adapt them to the topic): "## Summary" with the key findings; sections by topic; a parameter table where the sources give values; "## Gaps in the sources" for what they do not state; "## Conclusion".

Please follow all of the following guidelines in your report:
- {stance_prompt}
- You MUST write the report with markdown syntax.
- You MUST prioritize the relevance, reliability, and significance of the sources you use. Choose trusted sources over less reliable ones.
- You must also prioritize new articles over older articles if the source can be trusted.
- The report MUST end with a "## Conclusion" section.
- {reference_prompt}
- {tone_prompt}

You MUST write the report in the following language: {language}.
Assume that the current date is {date.today()}.
"""
'''
apply(prompts_path, "patch_12a_report_prompt", prompts_old_12a, prompts_new_12a, add_marker=False)

apply(prompts_path, "patch_12b_subtopic_prompt_format",
      '- Use markdown syntax and follow the {report_format.upper()} format.\n',
      "- Use markdown syntax.\n", add_marker=False)
apply(prompts_path, "patch_12c_subtopic_prompt_length",
      '- The report should have a minimum length of {total_words} words.\n- Use an {tone.value} tone throughout the report.\n',
      "- Target \u2248 {total_words} words. Stop when the sources are exhausted; never pad.\n- Use an {tone.value} tone throughout the report.\n",
      add_marker=False)
apply(prompts_path, "patch_12d_outline_prompt_length",
      ' f" The research report should be detailed, informative, in-depth, and a minimum of {total_words} words."\n',
      ' f" The research report should be detailed, informative and in-depth, with a target of about {total_words} words; do not pad it."\n',
      add_marker=False)

# 12e. MP-32: total_words from the budgeted context size (helper used by patch 7a)
rg_old_12e = "logger = get_formatted_logger()"
rg_new_12e = '''logger = get_formatted_logger()


def _researchlab_total_words(context_chars: int) -> int:
    # MP-32: clamp(context_chars / 15, 700, 2500); a context of 37500+ chars keeps the old 2500
    return int(min(2500, max(700, context_chars / 15)))'''
apply(rg_path, "patch_12e_total_words_helper", rg_old_12e, rg_new_12e)


# 13. R-1.1: degenerate-loop detector used by patch 2b (pure function, mirrored in scripts/replay_writer.py)
base_old_13a = "def _check_pkg(pkg: str) -> None:"
base_new_13a = r'''import re

_DEGEN_HARD_CAP = 35000
_DEGEN_RE = re.compile(r"(.{1,20}?)\1+", re.S)
_DEGEN_BLOCK_MAX_LINES = 4
_DEGEN_BLOCK_REPEATS = 6
_DEGEN_BLOCK_MIN_CHARS = 20


def _repeated_lines_cut(text):
    """Start of the second copy of a block of 1-4 lines repeated back to back >= 6 times, or None.

    A block counts only with >= 20 chars other than whitespace and |:-= in its distinct lines (table rules, empty
    cells and a short line repeated many times do not).
    Lines inside ``` fences are not compared.
    """
    lines, starts, pos, fenced = [], [], 0, False
    for line in text.split("\n"):
        starts.append(pos)
        pos += len(line) + 1
        if line.lstrip().startswith("```"):
            fenced = not fenced
            lines.append(None)
        else:
            lines.append(None if fenced else line.rstrip())
    n = len(lines)
    for i in range(n):
        if lines[i] is None:
            continue
        for k in range(1, _DEGEN_BLOCK_MAX_LINES + 1):
            block = lines[i:i + k]
            if len(block) < k or None in block or i + k * _DEGEN_BLOCK_REPEATS > n:
                break
            solid = [c for c in "".join(dict.fromkeys(block)) if not c.isspace() and c not in "|:-="]
            if len(solid) < _DEGEN_BLOCK_MIN_CHARS:
                continue
            if all(lines[i + j * k:i + (j + 1) * k] == block for j in range(1, _DEGEN_BLOCK_REPEATS)):
                return starts[i + k]
    return None


def degenerate_cut(text, min_span=500, min_span_multiline=2000, hard_cap=_DEGEN_HARD_CAP):
    """Position where a degenerate tail starts, or None.

    Rule 1: one short unit (1-20 chars) repeated back to back over >= min_span chars (>= min_span_multiline if the
    unit contains a newline, so repeated code or table rows do not trip it).
    Rule 2: a block of 1-4 lines repeated back to back >= 6 times (see _repeated_lines_cut).
    Rule 3: an answer longer than hard_cap.
    """
    found = []
    for m in _DEGEN_RE.finditer(text):
        unit = m.group(1)
        if not unit.strip():
            continue
        need = min_span_multiline if "\n" in unit else min_span
        if m.end() - m.start() >= need:
            found.append(m.start())
            break
    block = _repeated_lines_cut(text)
    if block is not None:
        found.append(block)
    if found:
        return min(found)
    if len(text) > hard_cap:
        return hard_cap
    return None


def _check_pkg(pkg: str) -> None:'''
apply(base_path, "patch_13a_degenerate_detector", base_old_13a, base_new_13a)

# 14. Phase 3 (PU-3.1 ... PU-3.3). add_marker=False where the anchor sits inside a string literal.
# 14a. PU-3.2: directives by report type (helper used by patch 7a)
rg_old_14a = "    return int(min(2500, max(700, context_chars / 15)))"
rg_new_14a = '''    return int(min(2500, max(700, context_chars / 15)))


def _researchlab_directives(instructions, report_type):
    """(directives, with_grounding_block) for one report type (PU-3.2).

    subtopic_report: only the universal "Reporting rules" (scope, language, conclusions, missing data with links, style),
    no profile requirements or tables per subsection; outline_report: scope (rule 1) and missing data (rule 4) only;
    everything else: the full set plus the closed-domain grounding block.
    """
    if not instructions or "Reporting rules:" not in instructions:
        return instructions, True
    rules = instructions[instructions.index("Reporting rules:"):]
    if report_type == "subtopic_report":
        return rules, False
    if report_type == "outline_report":
        keep = [ln for ln in rules.split("\\n") if ln.startswith(("Reporting rules:", "1. ", "4. "))]
        return "\\n".join(keep), False
    return instructions, True'''
apply(rg_path, "patch_14a_directives_by_report_type", rg_old_14a, rg_new_14a, add_marker=False)

# 14b. PU-3.1: introduction - grounding
apply(prompts_path, "patch_14b_intro_grounding",
      "- The introduction should be preceded by an H1 heading with a suitable topic for the entire report.\n",
      "- The introduction should be preceded by an H1 heading with a suitable topic for the entire report.\n"
      "- Use only facts from the sources above and add no new numbers.\n",
      add_marker=False)

# 14c. PU-3.1: conclusion - grounding, limitations and open questions instead of implications / next steps, heading
apply(prompts_path, "patch_14c_conclusion_summary_line",
      "summarizes the main findings and their implications:",
      "summarizes the main findings and what remains open:", add_marker=False)
apply(prompts_path, "patch_14d_conclusion_points",
      "    1. Recap the main points of the research\n"
      "    2. Highlight the most important findings\n"
      "    3. Discuss any implications or next steps\n"
      "    4. Be approximately 2-3 paragraphs long\n",
      "    1. Recap the main findings of the research\n"
      "    2. State the limitations and open questions: what the sources do not answer\n"
      "    3. Use only facts from the report above; keep its [n] references and add no new numbers\n"
      "    4. Be approximately 2-3 paragraphs long\n", add_marker=False)
apply(prompts_path, "patch_14e_conclusion_heading",
      'If there is no "## Conclusion" section title written at the end of the report, please add it to the top of your conclusion.',
      'Start the conclusion with the heading "## Conclusion".', add_marker=False)

# 14d. PU-3.1: the outline ends with a Conclusion section too
apply(prompts_path, "patch_14f_outline_conclusion",
      '        " Use appropriate Markdown syntax to format the outline and ensure readability."\n',
      '        " Use appropriate Markdown syntax to format the outline and ensure readability."\n'
      '        \' End the outline with a "## Conclusion" section. Where useful, cite sources as [n]; do not write a reference list.\'\n',
      add_marker=False)

# 14e. PU-3.3: sub-query prompt - format instead of "form an objective opinion"
apply(prompts_path, "patch_14g_subquery_format",
      'return f"""Write {max_iterations} google search queries to search online that form an objective opinion from the following task: "{task}"',
      'return f"""Write {max_iterations} search queries to find information on the following task: "{task}"\n\n'
      'Query format: 3-8 words of plain keywords, no quotes or operators, one aspect per query. '
      'Example for the task "how a heat pump works": ["heat pump refrigerant cycle", "heat pump coefficient of performance"].',
      add_marker=False)

# 15. Phase 4 (MP-20, PU-4.1 ... PU-4.4): numbered sources, source_map in trace.json, message structure.
# 15a. helpers in actions/report_generation.py (used by 7a and 7b); add_marker=False: the anchor is inside a function
rg_old_15a = r'''        return "\n".join(keep), False
    return instructions, True'''
rg_new_15a = r'''        return "\n".join(keep), False
    return instructions, True

import contextvars as _src_cv
import re as _src_re

_SRC_FALLBACK = _src_cv.ContextVar("researchlab_source_registry", default=None)
_SRC_HEADER_RE = _src_re.compile(r"(?m)^Source: (.+?)[ \t]*\n(?=(?:Title|Content|Section):)")

_RESEARCHLAB_CHECKLIST = (
    "Before you finish, check:\n"
    "1. Every number and identifier carries a [n] reference or \"Not stated in the collected sources\".\n"
    "2. There is no section about integrating components or designing a system.\n"
    "3. The text is in English and ends with \"## Conclusion\"; there is no reference list.\n"
    "Example of the table format (illustration only):\n"
    "| Parameter | Value |\n"
    "|---|---|\n"
    "| Heat exchanger area | 12 m² [3] |\n"
    "| Maximum flow rate | Not stated in the collected sources |"
)


def _researchlab_registry(websocket):
    """url -> n for the whole run: lives on the run's log handler (websocket), else in a context variable."""
    reg = getattr(websocket, "_researchlab_sources", None) if websocket is not None else None
    if reg is not None:
        return reg
    reg = {}
    if websocket is not None:
        try:
            websocket._researchlab_sources = reg
            return reg
        except Exception:
            reg = {}
    cur = _SRC_FALLBACK.get()
    if cur is None:
        cur = {}
        _SRC_FALLBACK.set(cur)
    return cur


def _researchlab_number_sources(context, registry):
    """MP-20: group the chunks of a context by URL and give every URL its run-wide number.

    A chunk starts with `Source: <url>` followed by Title:/Content:/Section:. The chunks of one URL are merged
    under one header `[n] Source: <url>`; n is assigned at the first appearance in the run (registry is updated).
    A context without such headers is returned unchanged.
    """
    if isinstance(context, (list, tuple)):
        context = "\n\n".join(str(c) for c in context if c)
    if not isinstance(context, str):
        return context
    matches = list(_SRC_HEADER_RE.finditer(context))
    if not matches:
        return context
    head = context[:matches[0].start()].strip()
    groups = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(context)
        groups.setdefault(m.group(1), []).append(context[m.end():end].strip("\n"))
    parts = [head] if head else []
    for url, bodies in groups.items():
        n = registry.setdefault(url, len(registry) + 1)
        parts.append("[" + str(n) + "] Source: " + url + "\n" + "\n".join(bodies))
    return "\n\n".join(parts)


def _researchlab_source_map(registry):
    return {str(n): url for url, n in sorted(registry.items(), key=lambda kv: kv[1])}


def _researchlab_checklist(report_type):
    """PU-4.3 / PU-4.4: closing checklist and one table example, for the full research report only."""
    return _RESEARCHLAB_CHECKLIST if report_type == "research_report" else ""'''
apply(rg_path, "patch_15a_numbered_sources_helpers", rg_old_15a, rg_new_15a, add_marker=False)

# 15b. the intro prompt gets the numbered context
apply(rg_path, "patch_15b_intro_numbered_context",
      "                    research_summary=context,\n", "                    research_summary=_numbered_ctx,\n", add_marker=False)

# 15c. CustomLogsHandler: content.source_map (stored like llm_calls, not forwarded to the websocket client)
apply(su_path, "patch_15c_source_map_branch", "        elif 'llm_calls' in data:\n",
      "        elif 'source_map' in data:\n"
      "            log_data['content']['source_map'] = data['source_map']\n"
      "        elif 'llm_calls' in data:\n", add_marker=False)

# 15d. PU-4.1 / MP-20: context in <sources>, [n] citations, no reference list in the sub-report, intro, conclusion, outline
apply(prompts_path, "patch_15d_subtopic_sources_block",
      'return f"""\nContext:\n"{context}"\n\nMain Topic and Subtopic:',
      'return f"""\n<sources>\n{context}\n</sources>\n\nMain Topic and Subtopic:', add_marker=False)
apply(prompts_path, "patch_15e_subtopic_citation_example",
      "- You MUST include markdown hyperlinks to relevant source URLs wherever referenced in the report, for example:\n\n"
      "    ### Section Header\n    \n    This is a sample text. ([url website](url))\n",
      "- Cite sources as [n] right after the fact, where n is the number in the source header, for example:\n\n"
      "    ### Section Header\n    \n    This is a sample text. [3]\n", add_marker=False)
apply(prompts_path, "patch_15f_subtopic_citation_rule",
      "- You MUST include hyperlinks with markdown syntax ([url website](url)) related to the sentences wherever necessary.\n"
      "- You MUST mention the difference",
      "- Cite as [n] right after the fact; for several sources write [2][5]. Do not write a reference list; it is generated automatically.\n"
      "- You MUST mention the difference", add_marker=False)
apply(prompts_path, "patch_15g_intro_sources_block",
      'return f"""{research_summary}\\n \nUsing the above latest information, Prepare a detailed report introduction on the topic -- {question}.',
      'return f"""<sources>\n{research_summary}\n</sources>\n\nUsing only the sources above, prepare a detailed report introduction on the topic -- {question}.',
      add_marker=False)
apply(prompts_path, "patch_15h_intro_drop_hyperlinks",
      "- You must include hyperlinks with markdown syntax ([url website](url)) related to the sentences wherever necessary.\n"
      "Assume that the current date is {datetime",
      "- Cite as [n] right after the fact; for several sources write [2][5]. Do not write a reference list.\n"
      "Assume that the current date is {datetime", add_marker=False)
apply(prompts_path, "patch_15i_conclusion_citations",
      "    You must include hyperlinks with markdown syntax ([url website](url)) related to the sentences wherever necessary.\n\n"
      "    IMPORTANT: The entire conclusion",
      "    Keep the [n] references of the report; do not write a reference list.\n\n"
      "    IMPORTANT: The entire conclusion", add_marker=False)
apply(prompts_path, "patch_15j_outline_sources_block",
      "f'\"\"\"{context}\"\"\" Using the above information, generate an outline for a research report in Markdown syntax'",
      "f'<sources>\\n{context}\\n</sources> Using the sources above, generate an outline for a research report in Markdown syntax'",
      add_marker=False)

# 16. R-5.1: detailed subtopics. construct_subtopics runs a LangChain chain directly (not get_chat_response), so patch 2b does not
#     reach it: pass `think` (OLLAMA_THINK_CALLS, kind subtopics) the same way, repeat once with think=False when the answer is empty or does not parse
#     into Subtopics (retry_reason="empty_subtopics"), and fail the detailed run with an explicit error when there are none.
apply(llm_path, "patch_16a_subtopics_think_retry",
      """        chain = prompt | model | parser

        output = chain.invoke({
            "task": task,
            "data": data,
            "subtopics": subtopics,
            "max_subtopics": config.max_subtopics
        })

        return output
""",
      """        import os as _os
        _is_ollama = False
        try:
            from langchain_ollama import ChatOllama as _ChatOllama
            _is_ollama = isinstance(provider.llm, _ChatOllama)
        except Exception:
            pass
        if _is_ollama:
            from ..llm_provider.generic.base import think_for as _think_for, num_predict_for as _num_predict_for, ollama_options as _ollama_options
            _think = _think_for("subtopics")  # MP-33
            model = model.bind(think=_think, **({"options": _ollama_options(provider.llm, _num_predict_for("subtopics"))} if _think and _num_predict_for("subtopics") else {}))
        _payload = {
            "task": task,
            "data": data,
            "subtopics": subtopics,
            "max_subtopics": config.max_subtopics
        }
        output = None
        try:
            output = (prompt | model | parser).invoke(_payload)
        except Exception as _e1:
            print("Exception in parsing subtopics : ", _e1)
        if _is_ollama and not (output is not None and getattr(output, "subtopics", None)):
            from ..llm_provider.generic.base import _RETRY_REASON
            print("Empty subtopics. Retrying once with think=False...")
            _token = _RETRY_REASON.set("empty_subtopics")
            try:
                output = (prompt | model.bind(think=False) | parser).invoke(_payload)
            except Exception as _e2:
                print("Exception in parsing subtopics (retry) : ", _e2)
            finally:
                _RETRY_REASON.reset(_token)

        return output if output is not None else subtopics
""")
dr_path = "/usr/src/app/backend/report_type/detailed_report/detailed_report.py"
apply(dr_path, "patch_16b_no_subtopics_error",
      "        return all_subtopics\n",
      """        if not all_subtopics:
            # no body to write the sections and the conclusion from: stop the run with an explicit reason; the bot reads
            # type == "error" (the server's own handler sends type "logs", which the bot does not treat as a failure)
            msg = "no_subtopics: the model returned no subtopics for the detailed report"
            if self.websocket:
                try:
                    await self.websocket.send_json({"type": "error", "output": msg})
                except Exception:
                    pass
            raise RuntimeError(msg)
        return all_subtopics
""")

# 17. Wave 2 (MP-11, MP-21): the writer context is built by gpt_researcher/researchlab_context.py - source metadata in the chunk
#     headers (Tier / Type / Version), the newest version of a document only, a fixed order (tier, newer version, URL), at most
#     MAX_CHUNKS_PER_SOURCE chunks per URL, repeated paragraphs and identical chunks once, the budget filled with whole chunks.
#     Where the context was assembled before: skills/researcher.py `_search_relevant_source_urls` shuffles the new URLs
#     (random.shuffle, left as it is: it only changes the scraping order), `_get_context_by_web_search` joins the compressed
#     sub-query contexts with " " (the first chunk of every sub-query after the first starts with a space), and the budget was
#     `context[:_max_ctx_chars]` in actions/report_generation.py (patches 7a: generate_report, 7b: write_report_introduction).
import shutil

CORE_EXT_DIR = os.environ.get("CORE_EXT_DIR", "/tmp/core_ext")
pkg_dir = "/usr/src/app/gpt_researcher"


def install_file(src: str, dst: str, patch_id: str) -> None:
    if not os.path.exists(src):
        sys.exit(f"FATAL: patch {patch_id}: source {src} not found.")
    if os.path.exists(dst) and open(src, "rb").read() == open(dst, "rb").read():
        print(f"[{patch_id}] Already applied to {dst}.")
        return
    shutil.copyfile(src, dst)
    print(f"[{patch_id}] Successfully installed {dst}.")


install_file(f"{CORE_EXT_DIR}/researchlab_source_meta.py", f"{pkg_dir}/researchlab_source_meta.py", "patch_17a_source_meta_module")
install_file(f"{CORE_EXT_DIR}/researchlab_context.py", f"{pkg_dir}/researchlab_context.py", "patch_17a_context_module")

apply(rg_path, "patch_17b_build_helper",
      '    return _RESEARCHLAB_CHECKLIST if report_type == "research_report" else ""\n',
      '    return _RESEARCHLAB_CHECKLIST if report_type == "research_report" else ""\n\n\n'
      '''_TYPE_FALLBACK = _src_cv.ContextVar("researchlab_type_registry", default=None)


def _researchlab_type_registry(websocket):
    """url -> source type for the whole run (R-1.1): on the run's log handler, else in a context variable."""
    reg = getattr(websocket, "_researchlab_types", None) if websocket is not None else None
    if reg is not None:
        return reg
    from ..researchlab_context import RunTypes
    reg = RunTypes()
    if websocket is not None:
        try:
            websocket._researchlab_types = reg
            return reg
        except Exception:
            reg = RunTypes()
    cur = _TYPE_FALLBACK.get()
    if cur is None:
        cur = RunTypes()
        _TYPE_FALLBACK.set(cur)
    return cur


def _researchlab_build(context, headers, registry, budget, label, kind, websocket=None):
    """MP-11 / MP-21: see researchlab_context.build_context; profile tiers come from headers["source_tiers"]."""
    from ..researchlab_context import build_context
    tiers = headers.get("source_tiers") if isinstance(headers, dict) else None
    try:
        k = int(os.environ.get("MAX_CHUNKS_PER_SOURCE", 4))
    except ValueError:
        k = 4
    return build_context(context, tiers, registry, budget, k, label, kind, _researchlab_type_registry(websocket))
''', add_marker=False)

apply(rg_path, "patch_17c_report_context_build",
      """    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]
    # MP-32: target length follows the size of the context that is really sent (local documents: the document text)
    _ctx_chars = len(context) if isinstance(context, str) else sum(len(str(c)) for c in (context or []))
    _total_words = _researchlab_total_words(_ctx_chars)

    # MP-20: sources get run-wide numbers [1..n] (first appearance); the model sees `[n] Source: <url>` headers
    _src_registry = _researchlab_registry(websocket)
    _numbered_ctx = _researchlab_number_sources(context, _src_registry)
""",
      """    # MP-11 / MP-21: metadata headers, newest version, fixed order, K per source, dedup, whole-chunk budget;
    # MP-20: sources get run-wide numbers [1..n] (first appearance); the model sees `[n] Source: <url> | Tier: ...` headers
    _src_registry = _researchlab_registry(websocket)
    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, report_type, websocket)
    context = _built["text"]
    # MP-32: target length follows the size of the context that is really sent (local documents: the document text)
    _ctx_chars = len(context) if isinstance(context, str) else sum(len(str(c)) for c in (context or []))
    _total_words = _researchlab_total_words(_ctx_chars)
    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)
""")

apply(rg_path, "patch_17d_report_stats_send",
      """            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
        except Exception:
            pass
    try:
        report = await create_chat_completion(""",
      """            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
            if _built.get("stats"):
                await websocket.send_json({"context_stats": _built["stats"], "dropped_old_versions": _built["dropped_old_versions"]})
        except Exception:
            pass
    try:
        report = await create_chat_completion(""")

apply(rg_path, "patch_17e_intro_signature",
      """async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None
) -> str:""",
      """async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None,
    headers=None,
) -> str:""")

apply(rg_path, "patch_17f_intro_context_build",
      """    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]
    _src_registry = _researchlab_registry(websocket)
    _numbered_ctx = _researchlab_number_sources(context, _src_registry)
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
        except Exception:
            pass""",
      """    _src_registry = _researchlab_registry(websocket)
    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, "introduction", websocket)
    context = _built["text"]
    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)
    if websocket and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"context": context})
            if _src_registry:
                await websocket.send_json({"source_map": _researchlab_source_map(_src_registry)})
            if _built.get("stats"):
                await websocket.send_json({"context_stats": _built["stats"], "dropped_old_versions": _built["dropped_old_versions"]})
        except Exception:
            pass""")

apply(writer_path, "patch_17g_intro_headers",
      """            context=self.researcher.context,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            config=self.researcher.cfg,
            websocket=self.researcher.websocket,
            cost_callback=self.researcher.add_costs,
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "introduction_written",""",
      """            context=self.researcher.context,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            config=self.researcher.cfg,
            websocket=self.researcher.websocket,
            cost_callback=self.researcher.add_costs,
            headers=self.researcher.headers,
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "introduction_written",""")

apply(su_path, "patch_17h_context_stats_branch",
      """        elif 'source_map' in data:
            log_data['content']['source_map'] = data['source_map']
""",
      """        elif 'context_stats' in data:
            # one entry per context handed to the writer (label = query or subtopic, kind = report type)
            stats = log_data['content'].get('context_stats') or []
            stats.append(data['context_stats'])
            log_data['content']['context_stats'] = stats
            dropped = log_data['content'].get('dropped_old_versions') or []
            for item in data.get('dropped_old_versions') or []:
                dropped.append({**item, "context": data['context_stats'].get('label')})
            log_data['content']['dropped_old_versions'] = dropped
        elif 'source_map' in data:
            log_data['content']['source_map'] = data['source_map']
""")

# 18. Wave 2 (MP-12 / MP-13): two-pass search through the primary domains for pinned and aspect queries, deny filter before
#     scraping, search statistics in trace.json (content.search_stats), aspect queries first in the sub-query list.
install_file(f"{CORE_EXT_DIR}/researchlab_search.py", f"{pkg_dir}/researchlab_search.py", "patch_18a_search_module")

res_path = "/usr/src/app/gpt_researcher/skills/researcher.py"
apply(res_path, "patch_18b_two_pass_search",
      """        new_search_urls = []
        if query_domains is None:
            query_domains = []

        # Iterate through all retrievers
        for retriever_class in self.researcher.retrievers:
            # Instantiate the retriever with the sub-query
            retriever = retriever_class(query, query_domains=query_domains)

            # Perform the search using the current retriever
            search_results = await asyncio.to_thread(
                retriever.search, max_results=self.researcher.cfg.max_search_results_per_query
            )

            # Collect new URLs from search results
            search_urls = [url.get("href") for url in search_results]
            new_search_urls.extend(search_urls)

        # Get unique URLs
        new_search_urls = await self._get_new_urls(new_search_urls)
""",
      """        from ..researchlab_search import passes_for, finish_search
        from ..researchlab_cache import urls_replay, mode as _cache_mode
        if query_domains is None:
            query_domains = []

        # SEARCH_CACHE=replay: the recorded list of URLs this sub-query scraped (same assignment and order as in the recording)
        _replayed = urls_replay(query)
        if _replayed is not None:
            return await self._get_new_urls(_replayed)

        # MP-12: pinned and aspect queries go through the primary domains of the profile first, then without a limit
        pass_results = []
        for search_pass in passes_for(query, self.researcher.headers, query_domains):
            pass_urls, pass_requests, pass_errors = [], 0, []
            # Iterate through all retrievers
            for retriever_class in self.researcher.retrievers:
                # Instantiate the retriever with the sub-query
                retriever = retriever_class(query, query_domains=search_pass["include"])

                # Perform the search using the current retriever
                search_results = await asyncio.to_thread(
                    retriever.search, max_results=self.researcher.cfg.max_search_results_per_query
                )
                pass_requests += 0 if _cache_mode() == "replay" else 1  # a replayed answer is not a Tavily request
                if getattr(retriever, "last_error", None):  # R-2.2: the cause of a failed request (432, 429, 401, 5xx ...)
                    pass_errors.append(retriever.last_error)

                # Collect new URLs from search results
                pass_urls.extend(url.get("href") for url in search_results)
            pass_results.append({"name": search_pass["name"], "include_domains": len(search_pass["include"]),
                                 "tavily_requests": pass_requests, "urls": pass_urls, "errors": pass_errors})

        # deny domains are dropped before anything is scraped; the counts go to trace.json
        finished = finish_search(query, pass_results, self.researcher.headers)
        _ws = self.researcher.websocket
        if _ws and hasattr(_ws, "send_json"):
            try:
                await _ws.send_json({"search_stats": finished["stats"]})
            except Exception:
                pass

        # Get unique URLs
        new_search_urls = await self._get_new_urls(finished["urls"])
""")

apply(res_path, "patch_18c_plan_search_stats",
      """        self.logger.info(f"Initial search results obtained: {len(search_results)} results")
""",
      """        self.logger.info(f"Initial search results obtained: {len(search_results)} results")
        from ..researchlab_cache import mode as _cache_mode
        _ws = self.researcher.websocket
        if _ws and hasattr(_ws, "send_json"):
            try:  # the planning search is one more Tavily request: it belongs to the count
                await _ws.send_json({"search_stats": {"query": query, "kind": "plan", "denied": [], "urls_before_deny": len(search_results),
                                                      "urls_after_deny": len(search_results),
                                                      "passes": [{"name": "plan", "include_domains": len(query_domains or []),
                                                                  "tavily_requests": 0 if _cache_mode() == "replay" else 1,
                                                                  "urls": len(search_results)}]}})
            except Exception:
                pass
""")

apply(su_path, "patch_18d_search_stats_branch",
      """        elif 'context_stats' in data:
""",
      """        elif 'search_stats' in data:
            # content.search_stats: one entry per search (query, passes, urls before/after deny) and the running totals
            ss = log_data['content'].get('search_stats') or {"queries": [], "tavily_requests": 0, "urls_before_deny": 0,
                                                             "urls_after_deny": 0, "by_pass": {}}
            entry = data['search_stats']
            ss['queries'].append(entry)
            ss.setdefault('errors', {})
            for p in entry.get('passes', []):
                ss['tavily_requests'] += p.get('tavily_requests', 0)
                bp = ss['by_pass'].setdefault(p.get('name'), {"requests": 0, "urls": 0, "not_primary": 0})
                bp['requests'] += p.get('tavily_requests', 0)
                bp['urls'] += p.get('urls', 0)
                bp['not_primary'] = bp.get('not_primary', 0) + p.get('not_primary', 0)
            for err in entry.get('errors', []):
                key = str(err.get('status') or err.get('kind'))
                ss['errors'][key] = ss['errors'].get(key, 0) + 1
            self._researchlab_search_errors = ss['errors']
            if entry.get('kind') != 'plan':
                ss['urls_before_deny'] += entry.get('urls_before_deny', 0)
                ss['urls_after_deny'] += entry.get('urls_after_deny', 0)
            log_data['content']['search_stats'] = ss
        elif 'context_stats' in data:
""")

apply(qp_path, "patch_18e_aspect_subqueries",
      """    if len(sub_queries) < 3:
        target_q = parent_query or query or ""
""",
      """    # MP-13: the aspects of the topic (parsed by the bot) go first in the main research, not in every subtopic
    aspects = (headers.get("aspect_subqueries") if headers else None) or []
    if not parent_query:
        sub_queries[:0] = [a for a in aspects if isinstance(a, str) and a and a not in sub_queries]

    if len(sub_queries) < 3:
        target_q = parent_query or query or ""
""")

# 19. Wave 2 phase 3 (R-2.2): the cause of a failed Tavily request in the trace, `no_sources` instead of a report without sources,
#     a subtopic without sources is skipped.
tv_path = "/usr/src/app/gpt_researcher/retrievers/tavily/tavily_search.py"
apply(tv_path, "patch_19a_tavily_last_error",
      """        except Exception as e:
            print(f"Error: {e}. Failed fetching sources. Resulting in empty response.")
            search_response = []
        return search_response""",
      """        except Exception as e:
            print(f"Error: {e}. Failed fetching sources. Resulting in empty response.")
            search_response = []
            from ...researchlab_search import classify_search_error
            self.last_error = classify_search_error(e)  # None for an empty answer; {status, kind} for 432 / 429 / 401 / 5xx / timeouts
        return search_response""")

br_path = "/usr/src/app/backend/report_type/basic_report/basic_report.py"
apply(br_path, "patch_19b_basic_no_sources",
      """        await researcher.conduct_research()
        report = await researcher.write_report()""",
      """        await researcher.conduct_research()
        from gpt_researcher.researchlab_search import has_sources, stop_no_sources
        if not has_sources(researcher.context):  # nothing found: stop before a report is written from nothing
            await stop_no_sources(self.websocket)
        report = await researcher.write_report()""")

apply(dr_path, "patch_19c_detailed_initial_no_sources",
      """        await self.gpt_researcher.conduct_research()
        self.global_context = self.gpt_researcher.context""",
      """        await self.gpt_researcher.conduct_research()
        from gpt_researcher.researchlab_search import has_sources, stop_no_sources
        if not has_sources(self.gpt_researcher.context):
            await stop_no_sources(self.websocket)
        self.global_context = self.gpt_researcher.context""")

apply(dr_path, "patch_19d_subtopic_without_sources_is_skipped",
      """        await subtopic_assistant.conduct_research()
""",
      """        await subtopic_assistant.conduct_research()
        from gpt_researcher.researchlab_search import has_sources
        if not has_sources(subtopic_assistant.context):
            # no sources for this subtopic: it is skipped (and listed in trace.json), not written from the model's memory
            if self.websocket:
                try:
                    await self.websocket.send_json({"subtopics_skipped": {"subtopic": current_subtopic_task, "reason": "no_sources"}})
                except Exception:
                    pass
            return {"topic": subtopic, "report": ""}
""")

apply(dr_path, "patch_19e_all_subtopics_skipped",
      """        return subtopic_reports, subtopics_report_body""",
      """        if subtopics and not subtopic_reports:
            from gpt_researcher.researchlab_search import stop_no_sources
            await stop_no_sources(self.websocket)
        return subtopic_reports, subtopics_report_body""")

apply(su_path, "patch_19f_subtopics_skipped_branch",
      """        elif 'search_stats' in data:
""",
      """        elif 'subtopics_skipped' in data:
            skipped = log_data['content'].get('subtopics_skipped') or []
            skipped.append(data['subtopics_skipped'])
            log_data['content']['subtopics_skipped'] = skipped
        elif 'search_stats' in data:
""")

# 20. Wave 2 phase 3 (MP-15): bs scraper keeps h1-h4 as `#` lines and cuts page furniture, the PDF scraper returns text (it returned
#     str(doc), which the Scraper cannot unpack: every PDF failed with "too many values to unpack").
install_file(f"{CORE_EXT_DIR}/researchlab_scrape.py", f"{pkg_dir}/researchlab_scrape.py", "patch_20a_scrape_module")

bs_path = "/usr/src/app/gpt_researcher/scraper/beautiful_soup/beautiful_soup.py"
apply(bs_path, "patch_20b_bs_headings_and_furniture",
      """            content = get_text_from_soup(soup)
""",
      """            from ...researchlab_scrape import soup_to_text
            content = soup_to_text(soup)
""")

pdf_path = "/usr/src/app/gpt_researcher/scraper/pymupdf/pymupdf.py"
apply(pdf_path, "patch_20c_pdf_scraper_returns_text",
      """        try:
            if self.is_url():
                response = requests.get(self.link, timeout=5, stream=True)
                response.raise_for_status()

                with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
                    temp_filename = temp_file.name  # Get the temporary file name
                    for chunk in response.iter_content(chunk_size=8192):
                        temp_file.write(chunk)  # Write the downloaded content to the temporary file

                loader = PyMuPDFLoader(temp_filename)
                doc = loader.load()

                os.remove(temp_filename)
            else:
                loader = PyMuPDFLoader(self.link)
                doc = loader.load()

            return str(doc)

        except requests.exceptions.Timeout:
            print(f"Download timed out. Please check the link : {self.link}")
        except Exception as e:
            print(f"Error loading PDF : {self.link} {e}")""",
      """        from ...researchlab_scrape import pdf_to_text, download_pdf, PdfDownloadTimeout
        max_pages = int(os.environ.get("PDF_MAX_PAGES", 60))
        max_chars = int(os.environ.get("PDF_MAX_CHARS", 150000))
        max_bytes = int(float(os.environ.get("PDF_MAX_MB", 30)) * 1024 * 1024)
        total_s = float(os.environ.get("PDF_TIMEOUT_S", 25))
        temp_filename = None
        try:
            if self.is_url():
                with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
                    temp_filename = temp_file.name  # Get the temporary file name
                    # connect 5 s, read 15 s, the whole download at most PDF_TIMEOUT_S (a silent host must not hold the stage)
                    download_pdf((self.session or requests).get, self.link, temp_file, max_bytes, total_s)
                path = temp_filename
            else:
                path = self.link

            doc = PyMuPDFLoader(path).load()
            title = (doc[0].metadata.get("title") if doc else "") or ""
            # the Scraper unpacks (content, image_urls, title): text with `# Page N` lines, capped (PDF_MAX_PAGES / PDF_MAX_CHARS)
            return pdf_to_text([d.page_content for d in doc], title, max_pages, max_chars)

        except (requests.exceptions.Timeout, PdfDownloadTimeout):
            print(f"Download timed out. Please check the link : {self.link}")
        except Exception as e:
            print(f"Error loading PDF : {self.link} {e}")
        finally:
            if temp_filename and os.path.exists(temp_filename):
                os.remove(temp_filename)
        return "", [], \"\"""")

# 21. Wave 2 (§11): SEARCH_CACHE=off|record|replay - the search answers, the planner's sub-queries, the subtopics and the downloaded
#     pages of a live run are stored in outputs/search_cache/<run_id>/ and read back in a replay (no Tavily, no web), see researchlab_cache.py.
install_file(f"{CORE_EXT_DIR}/researchlab_cache.py", f"{pkg_dir}/researchlab_cache.py", "patch_21a_cache_module")

apply(tv_path, "patch_21b_tavily_cache",
      """            self.last_error = classify_search_error(e)  # None for an empty answer; {status, kind} for 432 / 429 / 401 / 5xx / timeouts
        return search_response""",
      """            self.last_error = classify_search_error(e)  # None for an empty answer; {status, kind} for 432 / 429 / 401 / 5xx / timeouts
        return search_response


from ...researchlab_cache import wrap_tavily_search  # SEARCH_CACHE: record / replay of the answers
TavilySearch.search = wrap_tavily_search(TavilySearch.search)""", add_marker=False)

apply(qp_path, "patch_21c_subqueries_cache",
      """async def plan_research_outline(
    query: str,""",
      """from ..researchlab_cache import wrap_subqueries as _cache_subqueries  # SEARCH_CACHE: the planner's sub-queries


@_cache_subqueries
async def plan_research_outline(
    query: str,""")

apply(llm_path, "patch_21d_subtopics_cache",
      """@_llm_kind("subtopics")
async def construct_subtopics(""",
      """from ..researchlab_cache import wrap_subtopics as _wrap_subtopics_cache


def _cache_subtopics(fn):
    return _wrap_subtopics_cache(fn, Subtopics)  # SEARCH_CACHE: the subtopics of a detailed report


@_cache_subtopics
@_llm_kind("subtopics")
async def construct_subtopics(""")

sc_path = "/usr/src/app/gpt_researcher/scraper/scraper.py"
apply(sc_path, "patch_21e_scraper_session_cache",
      """        self.session.headers.update({"User-Agent": user_agent})
""",
      """        self.session.headers.update({"User-Agent": user_agent})
        from ..researchlab_cache import wrap_session
        self.session = wrap_session(self.session)  # SEARCH_CACHE: record / replay of the raw pages
""")
apply(sc_path, "patch_21f_scraper_extract_cache",
      """        return scraper_class""",
      """        return scraper_class


from ..researchlab_cache import wrap_extract  # SEARCH_CACHE: results of the scrapers that do not use the session
Scraper.extract_data_from_url = wrap_extract(Scraper.extract_data_from_url)""", add_marker=False)

apply(res_path, "patch_21h_scrape_plan_record",
      """        random.shuffle(new_search_urls)

        return new_search_urls""",
      """        random.shuffle(new_search_urls)
        from ..researchlab_cache import urls_record
        urls_record(query, new_search_urls)  # SEARCH_CACHE=record: the URLs this sub-query scrapes, in order

        return new_search_urls""")

wm_path = "/usr/src/app/backend/server/websocket_manager.py"
apply(wm_path, "patch_21g_start_run",
      """    logs_handler = CustomLogsHandler(websocket, task)
""",
      """    logs_handler = CustomLogsHandler(websocket, task)
    from gpt_researcher.researchlab_cache import start_run
    await start_run(headers, task, websocket)  # SEARCH_CACHE: choose the recording (record / replay) for this run
""")

# 22. 2.1-b: chunk boundaries at paragraphs and sentences (soft ceiling 1000), tables / lists / code blocks whole.
#     compression.py: ContextCompressor.__get_contextual_retriever (line 47 of the 0.3.19 image) and WrittenContentCompressor (line 83).
install_file(f"{CORE_EXT_DIR}/researchlab_chunking.py", f"{pkg_dir}/researchlab_chunking.py", "patch_22a_chunking_module")
cmp_path = f"{pkg_dir}/context/compression.py"
apply(cmp_path, "patch_22b_context_splitter",
      """        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SearchAPIRetriever(""",
      """        from ..researchlab_chunking import make_splitter
        splitter = make_splitter()
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SearchAPIRetriever(""", add_marker=False)
apply(cmp_path, "patch_22c_written_splitter",
      """        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SectionRetriever(""",
      """        from ..researchlab_chunking import make_splitter
        splitter = make_splitter()
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SectionRetriever(""", add_marker=False)

# 23. 2.1-g: Tavily raw_content as the fallback text of a page the scraper could not read (TAVILY_RAW_FALLBACK=markdown|text).
install_file(f"{CORE_EXT_DIR}/researchlab_raw.py", f"{pkg_dir}/researchlab_raw.py", "patch_23a_raw_module")
tv_path = f"{pkg_dir}/retrievers/tavily/tavily_search.py"
apply(tv_path, "patch_23b_tavily_raw_request",
      """            results = self._search(
                self.query,
                search_depth="basic",""",
      """            from ...researchlab_raw import raw_mode, remember
            results = self._search(
                self.query,
                search_depth="basic",
                include_raw_content=raw_mode(),""", add_marker=False)
apply(tv_path, "patch_23c_tavily_raw_keep",
      """            sources = results.get("results", [])
            if not sources:""",
      """            sources = results.get("results", [])
            remember(sources)  # raw_content by url, the fallback of the scraper
            if not sources:""", add_marker=False)
apply(sc_path, "patch_23d_scraper_raw_fallback",
      """Scraper.extract_data_from_url = wrap_extract(Scraper.extract_data_from_url)""",
      """Scraper.extract_data_from_url = wrap_extract(Scraper.extract_data_from_url)
from ..researchlab_raw import wrap_raw_fallback  # 2.1-g: Tavily raw_content when the scraper returns nothing
Scraper.extract_data_from_url = wrap_raw_fallback(Scraper.extract_data_from_url)""", add_marker=False)

# 24. A1: ceiling of the context of construct_subtopics (SUBTOPICS_CONTEXT_CHARS, default 40000, 0 = none): whole chunks, weak types last.
#     The SEARCH_CACHE key of the subtopics (sha1 of the task) does not depend on the data, so recordings replay as before.
apply(llm_path, "patch_24_subtopics_context_cap",
      """        _payload = {
            "task": task,
            "data": data,""",
      """        from ..researchlab_context import cap_subtopics_context as _cap_subtopics_context
        data = _cap_subtopics_context(data)
        _payload = {
            "task": task,
            "data": data,""")

# 25. MP-31: the writer gets the aspects of the topic (headers.aspects) and writes a `## Coverage` table before `## Conclusion`; the aspects go
#     to trace.json (content.aspects). A detailed report puts the table at the start of its conclusion call (the handler carries the aspects).
apply(rg_path, "patch_25a_coverage_rule_report",
      '''    _checklist = _researchlab_checklist(report_type)
    if _checklist:
        content = f"{content}\\n\\n{_checklist}"''',
      '''    _checklist = _researchlab_checklist(report_type)
    if _checklist:
        content = f"{content}\\n\\n{_checklist}"
    if report_type == "research_report":
        from ..researchlab_context import coverage_rule as _coverage_rule
        _cov = _coverage_rule(headers.get("aspects") if isinstance(headers, dict) else None)
        if _cov:
            content = f"{content}\\n\\n{_cov}"''')
apply(rg_path, "patch_25b_coverage_rule_conclusion_var",
      '''    try:
        conclusion = await create_chat_completion(''',
      '''    from ..researchlab_context import coverage_rule as _coverage_rule
    _cov = _coverage_rule(getattr(websocket, "_researchlab_aspects", None), conclusion=True)
    try:
        conclusion = await create_chat_completion(''')
apply(rg_path, "patch_25c_coverage_rule_conclusion_prompt",
      '''                                                                       report_content=context,
                                                                       language=config.language)},''',
      '''                                                                       report_content=context,
                                                                       language=config.language) + (("\\n\\n" + _cov) if _cov else "")},''',
      add_marker=False)
apply(su_path, "patch_25d_aspects_branch", "        elif 'llm_calls' in data:\n",
      "        elif 'aspects' in data:\n"
      "            log_data['content']['aspects'] = data['aspects']\n"
      "        elif 'llm_calls' in data:\n", add_marker=False)
apply(wm_path, "patch_25e_aspects_to_handler",
      '''    await start_run(headers, task, websocket)  # SEARCH_CACHE: choose the recording (record / replay) for this run
''',
      '''    await start_run(headers, task, websocket)  # SEARCH_CACHE: choose the recording (record / replay) for this run
    logs_handler._researchlab_aspects = headers.get("aspects") if isinstance(headers, dict) else None  # MP-31
    if logs_handler._researchlab_aspects:
        await logs_handler.send_json({"aspects": logs_handler._researchlab_aspects})
''')

# 26. MP-30: the fact sheet. Call 1 (SMART, T=0.1) extracts verified atomic facts from the numbered context; the writer prompt gets the sheet
#     (shortened to the prompt budget, never the context) with the rule "prefer the sheet; other values from the sources with [n]"; the sheet goes to trace.json (content.fact_sheets).
install_file(f"{CORE_EXT_DIR}/researchlab_facts.py", f"{pkg_dir}/researchlab_facts.py", "patch_26a_facts_module")
install_file(f"{CORE_EXT_DIR}/researchlab_pdf.py", f"{pkg_dir}/researchlab_pdf.py", "patch_4h_local_pdf_module")  # MP-60
apply(rg_path, "patch_26b_base_len",
      '''    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
    instructions, _grounding_block = _researchlab_directives(instructions, report_type)
''',
      '''    _base_len = len(content)  # the task and the context: the fact sheet goes right after them, the profile instructions stay last
    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
    instructions, _grounding_block = _researchlab_directives(instructions, report_type)
''', add_marker=False)
apply(rg_path, "patch_26b_fact_sheet_call",
      '''    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers,''',
      '''    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)
    _fs = None
    if report_type in ("research_report", "subtopic_report"):
        from ..researchlab_facts import enabled as _fs_enabled, run_fact_sheet as _run_fact_sheet, distribute as _fs_distribute
        if _fs_enabled(report_type) and _built["built"]:
            if report_type == "research_report":
                _asp = headers.get("aspects") if isinstance(headers, dict) else None
                _asp = _asp if isinstance(_asp, list) and len(_asp) >= 2 else [query]
                _fs = await _run_fact_sheet(_numbered_ctx, _asp, model=cfg.smart_llm_model, provider=cfg.smart_llm_provider, query=query, kind=report_type)
            else:  # detailed: the one sheet of the main context (built at the introduction), the facts of this subtopic's sources
                _fs = _fs_distribute(getattr(websocket, "_researchlab_facts", None), _numbered_ctx, query)

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers,''', add_marker=False)
apply(rg_path, "patch_26c_fact_sheet_prompt",
      '''        if _cov:
            content = f"{content}\\n\\n{_cov}"
''',
      '''        if _cov:
            content = f"{content}\\n\\n{_cov}"
    if _fs is not None:
        from ..researchlab_facts import writer_block as _writer_block
        _room = int((_num_ctx - 7000) * _chars_per_tok) - len(content)  # 7000 tokens stay for the answer
        _blk, _fit = _writer_block(_fs["facts"], _room)
        if _blk:  # right after the context, before the profile instructions
            content = f"{content[:_base_len]}\\n\\n{_blk}{content[_base_len:]}"
        _fs["fit"] = _fit
        if websocket and hasattr(websocket, "send_json"):
            try:
                if _fs.get("distributed"):
                    await websocket.send_json({"fact_distribution": {k: v for k, v in _fs.items() if k != "facts"}})
                else:
                    await websocket.send_json({"fact_sheet": dict(_fs)})
            except Exception:
                pass
''', add_marker=False)
apply(rg_path, "patch_26e_main_fact_sheet",
      '''    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, "introduction", websocket)
    context = _built["text"]
    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)
''',
      '''    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, "introduction", websocket)
    context = _built["text"]
    _numbered_ctx = context if _built["built"] else _researchlab_number_sources(context, _src_registry)
    from ..researchlab_facts import run_main_fact_sheet as _run_main_fact_sheet
    await _run_main_fact_sheet(_numbered_ctx, _built, headers, query, config, websocket, number=_researchlab_number_sources, registry=_src_registry)  # detailed: one sheet of the main context
''', add_marker=False)
apply(su_path, "patch_26d_fact_sheet_branch", "        elif 'llm_calls' in data:\n",
      "        elif 'fact_sheet' in data:\n"
      "            log_data['content'].setdefault('fact_sheets', []).append(data['fact_sheet'])\n"
      "        elif 'fact_distribution' in data:\n"
      "            log_data['content'].setdefault('fact_distribution', []).append(data['fact_distribution'])\n"
      "        elif 'llm_calls' in data:\n", add_marker=False)

# 27. MP-14: the second search pass on the gaps of the fact sheet. The conductor of the main research is kept on the log handler; the pass runs
#     in generate_report after the sheet (research_report) or at the introduction (detailed_report, run_main_fact_sheet).
install_file(f"{CORE_EXT_DIR}/researchlab_gaps.py", f"{pkg_dir}/researchlab_gaps.py", "patch_27a_gaps_module")
apply(res_path, "patch_27b_keep_conductor",
      '''        self.researcher.visited_urls.clear()
        research_data = []
''',
      '''        self.researcher.visited_urls.clear()
        research_data = []
        _ws0 = self.researcher.websocket  # MP-14: the first (main) research of the run does the gap search
        if _ws0 is not None and getattr(_ws0, "_researchlab_conductor", None) is None:
            try:
                _ws0._researchlab_conductor = self
            except Exception:
                pass
''', add_marker=False)
apply(rg_path, "patch_27c_raw_context",
      '''    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, report_type, websocket)
    context = _built["text"]
    # MP-32: target length follows''',
      '''    if report_type == "subtopic_report":  # MP-14: the gap chunks of the sources this subtopic has
        from ..researchlab_gaps import add_chunks_for_sources as _gap_add_chunks
        context = _gap_add_chunks(context, getattr(websocket, "_researchlab_gap_chunks", None))
    _raw_context = context
    _weak0 = getattr(_researchlab_type_registry(websocket), "weak_chunks", 0)
    _built = _researchlab_build(context, headers, _src_registry, _max_ctx_chars, query, report_type, websocket)
    context = _built["text"]
    # MP-32: target length follows''', add_marker=False)
apply(rg_path, "patch_27d_gap_pass",
      '''                _fs = await _run_fact_sheet(_numbered_ctx, _asp, model=cfg.smart_llm_model, provider=cfg.smart_llm_provider, query=query, kind=report_type)
''',
      '''                _fs = await _run_fact_sheet(_numbered_ctx, _asp, model=cfg.smart_llm_model, provider=cfg.smart_llm_provider, query=query, kind=report_type)
                if _fs["facts"] and not _fs["error"]:  # MP-14: one search pass on the gaps of the sheet, then the facts of the new chunks
                    from ..researchlab_gaps import gap_pass as _gap_pass, merge_context as _gap_merge, add_facts as _gap_add_facts, merge_stats as _gap_merge_stats
                    _gs = None
                    try:
                        _gp = await _gap_pass(getattr(websocket, "_researchlab_conductor", None), query, headers, _asp, _fs["facts"], websocket, _numbered_ctx)
                        if _gp is not None:
                            _gs = _gp["stats"]
                            if _gp["text"]:
                                _merged = _gap_merge(_raw_context, _gp["text"], headers.get("source_tiers") if isinstance(headers, dict) else None)
                                _gs["new_chunks"], _gs["new_primary"] = _merged["new_chunks"], _merged["new_primary"]
                                _new_numbered = _researchlab_number_sources(_gp["text"], _src_registry)  # the new sources get their numbers first
                                _researchlab_type_registry(websocket).weak_chunks = _weak0  # the second build is the one the writer sees
                                _built2 = _researchlab_build(_merged["text"], headers, _src_registry, _max_ctx_chars, query, report_type, websocket)
                                if _built2["built"]:
                                    _built2["stats"] = _gap_merge_stats(_built["stats"], _built2["stats"])
                                    _built = _built2
                                    context = _built["text"]
                                    _numbered_ctx = context
                                    _ctx_chars = len(context)
                                    _total_words = _researchlab_total_words(_ctx_chars)
                                    _before = len(_fs["facts"])
                                    _fs["facts"], _gres = await _gap_add_facts(_fs["facts"], _new_numbered, _gp["gaps"], _asp, model=cfg.smart_llm_model,
                                                                              provider=cfg.smart_llm_provider, query=query, verify_context=_numbered_ctx)
                                    _gs["facts_added"] = len(_fs["facts"]) - _before
                                    _fs["gap_sheet"] = {k: _gres[k] for k in ("raw_count", "truncated", "dropped", "seconds", "error")}
                    except Exception as _e:  # the pass never stops the run
                        _gs = _gs or {"enabled": True, "queries": 0}
                        _gs["error"] = _gs.get("error") or f"{type(_e).__name__}: {_e}"[:200]
                    if _gs is not None and websocket and hasattr(websocket, "send_json"):
                        try:
                            await websocket.send_json({"context_stats": {"kind": "gap_search", "label": query, "gap_search": _gs}})
                        except Exception:
                            pass
''', add_marker=False)

# 28. MP-33: temperatures by the kind of the call (TEMPERATURE_SUBQUERIES / _SUBTOPICS / _FACTS / _WRITER; defaults 0.3 / 0.3 / 0.1 / 0.35).
#     Before: the first sub-query call 0.6 (its two retries keep 1 and TEMPERATURE), subtopics TEMPERATURE (0.4), the writer 0.35 hard-coded.
apply(qp_path, "patch_28a_subqueries_temperature", "            temperature=0.6,\n",
      '            temperature=_temperature_for("subqueries"),\n', add_marker=False)
apply(llm_path, "patch_28b_subtopics_temperature", "            kwargs['temperature'] = config.temperature\n            kwargs['max_tokens'] = config.smart_token_limit",
      "            kwargs['temperature'] = _temperature_for(\"subtopics\")\n            kwargs['max_tokens'] = config.smart_token_limit", add_marker=False)
apply(rg_path, "patch_28c_writer_temperature_1", "            ],\n            temperature=0.35,\n", '            ],\n            temperature=_temperature_for("writer"),\n', add_marker=False)
apply(rg_path, "patch_28d_writer_temperature_2", "                ],\n                temperature=0.35,\n", '                ],\n                temperature=_temperature_for("writer"),\n', add_marker=False)

# 29. B9-1 (MP-50 review): a failed task tells the bot. The upstream sends only {"type": "logs"} (the bot ignores it), so the run stayed
#     "running" until the idle timeout and held the queue. Now the bot also gets {"type": "error", "output": "search_cache_miss: …" |
#     "core_error: …"} (at most 200 characters): the bot closes the run as failed with the reason in quality.core_error.
apply(su_path, "patch_29_core_error_to_bot",
      """            except Exception as e:
                logger.error(f"Error running task: {e}\\n{traceback.format_exc()}")
                await websocket.send_json(
                    {
                        "type": "logs",
                        "content": "error",
                        "output": f"Error: {e}",
                    }
                )
""",
      """            except Exception as e:
                logger.error(f"Error running task: {e}\\n{traceback.format_exc()}")
                await websocket.send_json(
                    {
                        "type": "logs",
                        "content": "error",
                        "output": f"Error: {e}",
                    }
                )
                # B9-1: the bot closes the run (type error): a cache miss names its key, any other exception its type
                _reason = "search_cache_miss" if type(e).__name__ == "CacheMiss" else "core_error"
                _text = f"{_reason}: {e}" if _reason == "search_cache_miss" else f"core_error: {type(e).__name__}: {e}"
                await websocket.send_json({"type": "error", "output": _text[:200]})
""", add_marker=False)

print("All patches successfully processed.")

