FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 FACET_HOME=/data
WORKDIR /app
# libgomp: the OpenMP runtime the ONNX and Whisper engines use
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
# RapidOCR pulls the desktop build of OpenCV, which needs a display library; the headless build does the same work
RUN pip install -r requirements.txt \
 && pip uninstall -y opencv-python \
 && pip install opencv-python-headless
COPY facet facet
COPY samples samples
COPY eval eval
COPY docker_start.py ./
RUN useradd --create-home facet && mkdir -p /data && chown facet /data
USER facet
EXPOSE 8097
CMD ["python", "docker_start.py"]
