FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/portable_worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt && pip check
COPY am_hub_fiscal_portable_journal.py /app/
COPY deploy/portable_worker/worker.py /app/
USER 10001:10001
ENTRYPOINT ["python", "/app/worker.py"]
CMD ["--self-check"]
