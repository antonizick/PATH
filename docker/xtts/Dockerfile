# Optional GPU narration engine. Not built unless `--profile gpu` is used.
# First run downloads the ~1.9 GB XTTS v2 model into the path_xtts_models volume.
FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      curl espeak-ng libsndfile1 git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# transformers is pinned <5 — 5.x needs torch.float8_e8m0fnu (nightly only).
RUN pip install --no-cache-dir \
      "coqui-tts>=0.22.0" "transformers>=4.33,<5.0" \
      fastapi "uvicorn[standard]" python-multipart

COPY app.py /app/app.py
ENV COQUI_TOS_AGREED=1 XTTS_UPLOADS=/app/uploads XTTS_OUTPUTS=/app/outputs
EXPOSE 8300
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8300"]
