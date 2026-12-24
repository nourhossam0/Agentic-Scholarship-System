FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt requirements.lock .
# The lock file holds the exact versions this image was tested with.
RUN pip install -r requirements.txt -c requirements.lock
COPY ai_agent ai_agent
COPY backend backend
COPY db db
COPY docker docker
COPY frontend frontend
COPY mcp_server mcp_server
COPY prompts prompts
COPY research_engine research_engine
COPY simulator simulator
COPY scripts/load_new_programs.py scripts/load_scholarships.py scripts/load_program_costs.py scripts/load_program_requirements.py scripts/
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin studyqa
USER 10001
EXPOSE 8000
CMD ["python", "docker/entrypoint.py"]
