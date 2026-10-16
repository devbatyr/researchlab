FROM gptresearcher/gpt-researcher@sha256:8e0975ec9aaddc49c17c59568a25618c8a5f75b7a5f1fab35bc90e6c6dc950c7

USER root

# Install langchain-ollama with compatible langchain dependencies and tavily-python
RUN pip install --no-cache-dir \
    "langchain-ollama==0.2.3" \
    "langchain-core==0.3.41" \
    "langsmith==0.3.12" \
    "tavily-python==0.8.4"

# Fix File name too long error for non-ASCII/Cyrillic queries (max 255 bytes on ext4)
COPY scripts/patch_server_utils.py /tmp/patch_server_utils.py
COPY scripts/core_ext/ /tmp/core_ext/
RUN python /tmp/patch_server_utils.py && rm -rf /tmp/patch_server_utils.py /tmp/core_ext

# Clean up upstream default .env file so default keys/settings do not interfere
RUN rm -f /usr/src/app/.env

# Default scraper to BeautifulSoup ('bs')
ENV SCRAPER=bs

USER gpt-researcher
