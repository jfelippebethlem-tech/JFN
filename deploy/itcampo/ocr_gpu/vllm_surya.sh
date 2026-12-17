#!/bin/bash
# Sobe o vLLM nativo (sem docker) com o checkpoint do Surya na porta 8790 e espera ficar pronto.
# --mm-processor-cache-gb 0 (22/11/2026): o cache multimodal (padrão 4 GiB × processo API + núcleo) guarda imagens já
# processadas para reuso — página de OCR nunca se repete, então era RAM do WSL presa sem acerto nenhum.
# 17/12/2026 (dono: «pode baixar o vllm do surya também se precisar»): 0,45 NÃO SOBE — «No available memory for the
# cache blocks» (modelo + ativações passam de 3,6 GB). Volta a 0,60. Para dar a GPU ao PP-OCRv6 (OCR principal, 4 vagas)
# o Surya ficou DESLIGADO até o próximo boot do it-campo (só o boot o religa); o recorte cai em RapidOCR/Tesseract/visão.
cd ~/jfn-gpu
# 17/12/2026 (dono: «pode baixar o vllm do surya também se precisar»): MEDIDO — com o Surya de volta a 0,60 o PP-OCRv6
# (OCR principal, 4 vagas) caiu em CUDA error 4× em 15 min e ficou em ~80/h. Arquivo SURYA_PAUSADO = não sobe (o recorte
# cai em RapidOCR/Tesseract/visão). Apagar o arquivo religa no próximo ciclo do boot.
if [ -f ~/jfn-gpu/SURYA_PAUSADO ]; then echo "SURYA_PAUSADO presente — vLLM do Surya não sobe"; exit 0; fi
CK=$(.venv/bin/python -c "from surya.settings import settings; print(settings.SURYA_MODEL_CHECKPOINT)")
echo "checkpoint: $CK"
if ! curl -s -m3 http://127.0.0.1:8790/v1/models >/dev/null; then
  CC=gcc nohup setsid vllm-env/bin/vllm serve "$CK" --port 8790 --host 127.0.0.1 --dtype bfloat16 \
     --max-model-len 16384 --gpu-memory-utilization 0.60 --max-num-seqs 48 --mm-processor-cache-gb 0 --served-model-name "$CK" \
     > vllm_surya.log 2>&1 < /dev/null &
fi
for i in $(seq 1 100); do
  curl -s -m3 http://127.0.0.1:8790/v1/models >/dev/null && { echo "VLLM_PRONTO em $((i*5))s"; break; }
  sleep 5
done
tail -5 vllm_surya.log
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
