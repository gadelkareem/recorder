# Recorder: hourly sync with local Whisper and a local LLM (CPU, portable engines).
FROM mambaorg/micromamba:2-debian12-slim

COPY --chown=$MAMBA_USER:$MAMBA_USER environment.portable.yml /tmp/environment.yml
RUN micromamba install -y -n base -f /tmp/environment.yml && micromamba clean --all --yes

# Model cache lives in a volume; created here so the volume gets the right owner.
USER root
RUN mkdir -p /models /plaud /rclone /app/library && chown -R $MAMBA_USER:$MAMBA_USER /models /plaud /rclone /app
USER $MAMBA_USER

ENV HF_HOME=/models \
    RECORDER_LIBRARY=/app/library \
    PLAUD_TOKEN_FILE=/plaud/tokens.json \
    RCLONE_CONFIG=/rclone/rclone.conf \
    NO_OPEN=1 \
    NO_LOGIN=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PATH=/opt/conda/bin:$PATH

WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER sync.py summarize.py diarize.py gdrive.py drive_export.py rename.py mcp_server.py mcp_http.py alert.py loop.py viewer.html ./

CMD ["python", "loop.py"]
