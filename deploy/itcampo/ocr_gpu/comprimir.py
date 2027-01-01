"""Grava um modelo de recortes em 4 bits (a visão fica inteira), para os DOIS caberem juntos na placa. 1º/01/2027, no gabarito
(220 números): GLM-OCR inteiro 200 certos e 4 inventados, 2.154 MiB; em 4 bits 200 e 3, 859 MiB. O PaddleOCR-VL piorou em
4 bits (198 e 6): fica inteiro. Antes, as trocas entre os dois eram 59% do tempo do servidor e 77 GB relidos do disco por hora.

    USE_HUB_KERNELS=NO ~/ocr-vlm/.venv/bin/python deploy/itcampo/ocr_gpu/comprimir.py <pasta do modelo> <pasta nova>
    depois: ln -sfn <pasta nova> ~/ocr-vlm/modelos/glm-ocr   (ambiente: transformers, bitsandbytes, accelerate)
"""
import sys

import torch
from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

origem, destino = sys.argv[1:3]
quatro = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                            llm_int8_skip_modules=["visual", "lm_head"])
AutoModelForImageTextToText.from_pretrained(origem, dtype=torch.bfloat16, local_files_only=True, quantization_config=quatro,
                                            device_map={"": 0}).save_pretrained(destino)
AutoProcessor.from_pretrained(origem, local_files_only=True).save_pretrained(destino)
