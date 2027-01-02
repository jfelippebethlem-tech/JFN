#!/bin/bash
# Um ciclo da pré-leitura do E5 no Kaggle (tools/ocr_kaggle.py) — roda na VM-1 (o token do Kaggle mora aqui).
#   exportar (it-campo, cauda da fila) → dataset privado próprio do lote → notebook jfn-ocr-gpu (T4) → resultados →
#   importar no cache do E5 (it-campo) → apaga o dataset do lote.
# Kaggle SEMPRE grátis (dono 18/12/2026): a cota semanal de GPU acaba → o notebook não roda e o ciclo sai com erro;
# nada é pago. Uso: deploy/kaggle/ciclo.sh [max_docs] [max_mb]
set -euo pipefail
MAX_DOCS=${1:-400}
MAX_MB=${2:-1500}
K=~/.venv-kaggle/bin/kaggle
# CONTA (18/12/2026): uma conta por PESSOA (regra do Kaggle) — dono, Mariana, Helena. A do dono usa ~/.kaggle; as outras,
# ~/.kaggle-contas/<usuario>/access_token (KAGGLE_CONFIG_DIR). Cada uma tem o próprio notebook e a própria cota de GPU.
CONTA=${KAGGLE_CONTA:-jorgefelippeneto}
if [ "$CONTA" != jorgefelippeneto ]; then export KAGGLE_CONFIG_DIR=~/.kaggle-contas/$CONTA; fi
AQUI=$(cd "$(dirname "$0")" && pwd)
RAIZ=$(cd "$AQUI/../.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/jfn-kaggle-XXXXXX")
trap 'rm -rf "$TMP"' EXIT
L="l$(date -u +%m%d%H%M)${CONTA:0:3}"   # 2 contas no mesmo minuto não dividem a pasta
DS="$CONTA/jfn-ocr-$L"
it() { scp -q "$1" it-campo:"$2"; }
wsl() { printf '%s\n' "$1" > "$TMP/c.sh"; it "$TMP/c.sh" jfn_kaggle_c.sh; ssh it-campo 'wsl -e bash /mnt/c/Users/iterj/jfn_kaggle_c.sh'; }

echo "[kaggle] $L: exportando (até $MAX_DOCS docs / $MAX_MB MB)"
R=$(wsl "rm -rf ~/kaggle-ocr/$L && cd ~/JFN-worker && JFN_NO=itcampo nice -n 10 .venv/bin/python -m tools.ocr_kaggle exportar --pasta ~/kaggle-ocr/$L --max-docs $MAX_DOCS --max-mb $MAX_MB 2>/dev/null | tail -1")
echo "[kaggle] $R"
case "$R" in *'"docs": 0'*) echo "[kaggle] nada a exportar"; exit 0;; esac

mkdir -p "$TMP/ds/jfn/deploy/itcampo/ocr_gpu" "$TMP/ds/jfn/tools" "$TMP/k"
ssh it-campo "wsl -e bash -c \"cd ~/kaggle-ocr/$L && tar cf - manifesto.json pdfs\"" | tar xf - -C "$TMP/ds"
cp "$RAIZ/deploy/itcampo/ocr_gpu/ppocrv6_servidor.py" "$TMP/ds/jfn/deploy/itcampo/ocr_gpu/"
cp "$RAIZ/tools/sei_ocr_reserva.py" "$TMP/ds/jfn/tools/"; touch "$TMP/ds/jfn/tools/__init__.py"
printf '{"title": "jfn-ocr-%s", "id": "%s", "licenses": [{"name": "other"}]}\n' "$L" "$DS" > "$TMP/ds/dataset-metadata.json"
$K datasets create -p "$TMP/ds" -r zip -q >/dev/null
until $K datasets status "$DS" 2>&1 | grep -q ready; do sleep 15; done

cp "$AQUI/ocr_lote.py" "$TMP/k/"
printf '{"id": "%s/jfn-ocr-gpu", "title": "jfn-ocr-gpu", "code_file": "ocr_lote.py", "language": "python", "kernel_type": "script", "is_private": true, "enable_gpu": true, "enable_internet": true, "dataset_sources": ["%s"], "competition_sources": [], "kernel_sources": [], "machine_shape": "NvidiaTeslaT4"}\n' "$CONTA" "$DS" > "$TMP/k/kernel-metadata.json"
$K kernels push -p "$TMP/k" | tail -1
sleep 60
until s=$($K kernels status $CONTA/jfn-ocr-gpu 2>&1 | tail -1); echo "$s" | grep -qE "COMPLETE|ERROR|CANCEL"; do sleep 60; done
echo "[kaggle] $s"
echo "$s" | grep -q COMPLETE || { $K datasets delete "$DS" -y >/dev/null 2>&1 || true; exit 1; }

mkdir -p "$TMP/out"
timeout 900 $K kernels output $CONTA/jfn-ocr-gpu -p "$TMP/out" --file-pattern 'resultados\.jsonl' >/dev/null
it "$TMP/out/resultados.jsonl" "jfn_kaggle_$L.jsonl"
wsl "set -o pipefail; cd ~/JFN-worker && mv /mnt/c/Users/iterj/jfn_kaggle_$L.jsonl ~/kaggle-ocr/$L/resultados.jsonl && JFN_NO=itcampo .venv/bin/python -m tools.ocr_kaggle importar --resultados ~/kaggle-ocr/$L/resultados.jsonl --manifesto ~/kaggle-ocr/$L/manifesto.json 2>/dev/null | tail -1 && rm -rf ~/kaggle-ocr/$L/pdfs"
$K datasets delete "$DS" -y >/dev/null 2>&1 || echo "[kaggle] aviso: dataset $DS não apagado"
