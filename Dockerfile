FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hub hub
COPY samples samples
ENV HUB_DB=/data/hub.db
RUN useradd -m hub && mkdir /data && chown hub /data
USER hub
EXPOSE 8000
CMD ["uvicorn", "hub.main:app", "--host", "0.0.0.0", "--port", "8000"]
