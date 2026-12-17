#!/bin/bash
# Sobe o vLLM nativo (sem docker) com o checkpoint do Surya na porta 8790 e espera ficar pronto.
# --mm-processor-cache-gb 0 (22/11/2026): o cache multimodal (padrão 4 GiB × processo API + núcleo) guarda imagens já
# processadas para reuso — página de OCR nunca se repete, então era RAM do WSL presa sem acerto nenhum.
# 0.60→0.45 e 48→24 seqs (17/12/2026, dono: «pode baixar o vllm do surya também se precisar»): MEDIDO a GPU de 8 GB a
# 7,7 GB com o PP-OCRv6 (OCR principal, agora 4 vagas) caindo em CUDA error 700; o Surya é só o recorte e a volta do OCR.
cd ~/jfn-gpu
CK=$(.venv/bin/python -c "from surya.settings import settings; print(settings.SURYA_MODEL_CHECKPOINT)")
echo "checkpoint: $CK"
if ! curl -s -m3 http://127.0.0.1:8790/v1/models >/dev/null; then
  CC=gcc nohup setsid vllm-env/bin/vllm serve "$CK" --port 8790 --host 127.0.0.1 --dtype bfloat16 \
     --max-model-len 16384 --gpu-memory-utilization 0.45 --max-num-seqs 24 --mm-processor-cache-gb 0 --served-model-name "$CK" \
     > vllm_surya.log 2>&1 < /dev/null &
fi
for i in $(seq 1 100); do
  curl -s -m3 http://127.0.0.1:8790/v1/models >/dev/null && { echo "VLLM_PRONTO em $((i*5))s"; break; }
  sleep 5
done
tail -5 vllm_surya.log
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
