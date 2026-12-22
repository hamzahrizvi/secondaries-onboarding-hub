FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hub hub
COPY samples samples
ENV HUB_DB=/data/hub.db
# uid 1000 fixed: the Azure Files mount in infra/main.bicep is owned by it
RUN useradd -m -u 1000 hub && mkdir /data && chown hub /data
USER hub
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --start-interval=2s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
# Set HUB_SESSION_SECRET and the OIDC_* settings (including OIDC_TENANT_CLAIM) at run time.
CMD ["uvicorn", "hub.main:app", "--host", "0.0.0.0", "--port", "8000"]
