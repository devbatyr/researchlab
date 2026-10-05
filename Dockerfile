FROM gptresearcher/gpt-researcher:latest

USER root

# Install langchain-ollama with compatible langchain dependencies and tavily-python
RUN pip install --no-cache-dir \
    "langchain-ollama<0.3" \
    "langchain-core<0.4" \
    "langsmith<0.4,>=0.1.125" \
    "tavily-python>=0.5.0"

# Fix File name too long error for non-ASCII/Cyrillic queries (max 255 bytes on ext4)
COPY scripts/patch_server_utils.py /tmp/patch_server_utils.py
RUN python /tmp/patch_server_utils.py && rm -f /tmp/patch_server_utils.py

# Clean up upstream default .env file so default keys/settings do not interfere
RUN rm -f /usr/src/app/.env

# Default scraper to BeautifulSoup ('bs')
ENV SCRAPER=bs

USER gpt-researcher
