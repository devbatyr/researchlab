FROM gptresearcher/gpt-researcher:latest

# Install langchain-ollama with compatible langchain dependencies for Ollama local provider
RUN pip install --no-cache-dir \
    "langchain-ollama<0.3" \
    "langchain-core<0.4" \
    "langsmith<0.4,>=0.1.125"

# Fix File name too long error for non-ASCII/Cyrillic queries (max 255 bytes on ext4)
RUN python -c '\
path = "/usr/src/app/backend/server/server_utils.py"; \
with open(path, "r", encoding="utf-8") as f: content = f.read(); \
old_s = "truncated_task = task[:max_task_length] if len(task) > max_task_length else task\n    \n    # Reassemble and clean the filename\n    sanitized = f\"{prefix}_{timestamp}_{truncated_task}\"\n    return re.sub(r\"[^\\w\\s-]\", \"\", sanitized).strip()"; \
new_s = "task = re.sub(r\"[^\\w\\s-]\", \"\", task).strip()\n    while len(f\"{prefix}_{timestamp}_{task}.docx\".encode(\"utf-8\")) > 160 and len(task) > 0:\n        task = task[:-1].strip()\n    return f\"{prefix}_{timestamp}_{task}\""; \
content = content.replace(old_s, new_s); \
with open(path, "w", encoding="utf-8") as f: f.write(content)'

