import re

path = "/usr/src/app/backend/server/server_utils.py"
with open(path, "r", encoding="utf-8") as f:
    content = f.read()

old_s = 'truncated_task = task[:max_task_length] if len(task) > max_task_length else task\n    \n    # Reassemble and clean the filename\n    sanitized = f"{prefix}_{timestamp}_{truncated_task}"\n    return re.sub(r"[^\\w\\s-]", "", sanitized).strip()'

new_s = 'task = re.sub(r"[^\\w\\s-]", "", task).strip()\n    while len(f"{prefix}_{timestamp}_{task}.docx".encode("utf-8")) > 160 and len(task) > 0:\n        task = task[:-1].strip()\n    return f"{prefix}_{timestamp}_{task}"'

if old_s in content:
    content = content.replace(old_s, new_s)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print("server_utils.py successfully patched.")
else:
    print("Warning: target string not found in server_utils.py, might be already patched.")

# Patch GenericLLMProvider for Ollama num_ctx (default 32768)
provider_path = "/usr/src/app/gpt_researcher/llm_provider/generic/base.py"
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

