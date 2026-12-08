FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NEXO_DB=/data/nexo.sqlite3 NEXO_HOST=0.0.0.0 PORT=8765
WORKDIR /opt/nexo
COPY src/nexo ./nexo
RUN groupadd --gid 10001 nexo && useradd --uid 10001 --gid nexo --no-create-home nexo && install -d -o nexo -g nexo /data
USER 10001:10001
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=4s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3)"
ENTRYPOINT ["python","-m","nexo"]
CMD ["serve"]
