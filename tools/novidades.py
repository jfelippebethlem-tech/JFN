"""Radar SEMANAL de modelos, repositórios e programas que AINDA NÃO usamos (dono 1º/01/2027: «Ve se ha modelos melhores tambem
com certa regularidade. Ou mesmo novos gits e programas»). O que já usamos é atualizado pelas rotinas `atualizar_*`.

Só código e consulta pública sem chave (Hugging Face e GitHub): nenhuma IA, nenhum custo. NÃO baixa nem instala nada: cada
candidato entra na nota do vault, e só passa a uso depois de bancada nossa. Curtida e estrela medem procura, não qualidade.

    python -m tools.novidades [--simular]      → última linha: `novidades: {json}`
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
VISTOS = RAIZ / "data" / "novidades_vistas.json"
NOTA = Path(os.environ.get("JFN_VAULT") or Path.home() / "vault") / "notas" / "radar-modelos-e-programas.md"
CURTIDAS, ESTRELAS = 150, 1000
ADULTO = re.compile(r"nsfw|uncensored|abliterated", re.I)
POR_USO = 6                           # lista longa ninguém lê
IDADE_MODELO = 270                    # dias: mais velho que isso já foi visto nas bancadas da casa
IDADE_REPO = (30, 365)                # repositório de dias costuma ser moda ou estrela comprada
PARAMETROS = 9_000_000_000            # acima disso não cabe na placa de 8 GB nem com pesos de 4 bits
LIVRES = {"apache-2.0", "mit", "bsd-2-clause", "bsd-3-clause", "mpl-2.0", "gpl-3.0", "agpl-3.0", "lgpl-3.0", "cc-by-4.0", "gemma", "openrail"}
# uso nosso → consulta. Uso novo na casa = uma linha aqui
MODELOS = {
    "Leitura de documento (OCR)": "pipeline_tag=image-text-to-text&search=OCR",
    "Busca do cérebro": "pipeline_tag=feature-extraction",
    "Transcrição": "pipeline_tag=automatic-speech-recognition",
    "Voz": "pipeline_tag=text-to-speech",
    "Vídeo": "pipeline_tag=image-to-video",
    "Imagem": "pipeline_tag=text-to-image",
}
REPOS = {
    "Leitura de documento (OCR)": "topic:ocr",
    "Leitura de PDF": "topic:pdf-parser",
    "Captura de páginas": "topic:web-scraping",
    "Memória e grafo": "topic:knowledge-graph",
    "Claude Code": "topic:claude-code",
    "Compras públicas": "topic:procurement",
}


def _json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "radar/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def modelos(consulta: str, hoje: date) -> list[dict]:
    campos = "".join(f"&expand[]={c}" for c in ("createdAt", "likes", "tags", "safetensors", "gated"))
    saida = []
    for x in _json(f"https://huggingface.co/api/models?{consulta}&sort=trendingScore&direction=-1&limit=40{campos}"):
        licenca = next((t[8:] for t in x.get("tags") or [] if t.startswith("license:")), "")
        tamanho = (x.get("safetensors") or {}).get("total")
        if (x.get("likes") or 0) < CURTIDAS or x.get("gated") or ADULTO.search(x["id"]) or licenca not in LIVRES or (tamanho or 0) > PARAMETROS:
            continue
        if x["createdAt"][:10] < str(hoje - timedelta(days=IDADE_MODELO)):
            continue
        saida.append({"id": x["id"], "url": f"https://huggingface.co/{x['id']}", "desde": x["createdAt"][:10], "procura": x["likes"],
                      "licenca": licenca, "tamanho": f"{tamanho / 1e9:.1f} bi de parâmetros" if tamanho else "tamanho não declarado"})
    return saida


def repos(consulta: str, hoje: date) -> list[dict]:
    novo, velho = (hoje - timedelta(days=d) for d in IDADE_REPO)
    q = urllib.parse.quote(f"{consulta} created:{velho}..{novo} pushed:>{hoje - timedelta(days=30)} stars:>={ESTRELAS} archived:false")
    saida = []
    for x in _json(f"https://api.github.com/search/repositories?q={q}&sort=stars&per_page=15")["items"]:
        licenca = ((x.get("license") or {}).get("spdx_id") or "").lower()
        if licenca in LIVRES:
            saida.append({"id": x["full_name"], "url": x["html_url"], "desde": x["created_at"][:10], "procura": x["stargazers_count"],
                          "licenca": licenca, "tamanho": " ".join((x.get("description") or "").split())[:110].replace("|", "/")})
    return saida


def buscar(hoje: date, pausa: float = 7) -> tuple[dict[str, list[dict]], list[str]]:
    achados, erros = {}, []
    for tipo, fonte, usos in (("modelo", modelos, MODELOS), ("programa", repos, REPOS)):
        for uso, consulta in usos.items():
            try:
                achados[f"{uso} · {tipo}"] = fonte(consulta, hoje)[:POR_USO]
            except (OSError, ValueError, KeyError) as e:
                erros.append(f"{uso} · {tipo}: {type(e).__name__} {str(e)[:120]}")
            time.sleep(pausa)                     # o GitHub sem chave aceita 10 buscas por minuto
    return achados, erros


def nota(achados: dict[str, list[dict]], vistos: dict[str, str], hoje: date) -> str:
    linhas = ["---", "tipo: nota", f"data: {hoje}", "tags: [ferramentas, modelos, radar]",
              "resumo: modelos e programas abertos que ainda não usamos, refeito toda semana por tools/novidades.py", "---",
              "# Radar de modelos e programas", "",
              "Refeito toda semana. **Nada aqui foi testado por nós**: curtida e estrela medem procura, não qualidade.",
              "Entra em uso só depois de bancada. Vereditos: [[ferramentas-em-uso-e-alternativas-gratis-2026-12-22]].", ""]
    for uso, itens in achados.items():
        if itens:
            linhas += [f"## {uso}", "", "| | Candidato | Desde | Procura | Licença | Tamanho ou descrição |", "|---|---|---|---:|---|---|"]
            linhas += [f"| {'🆕' if vistos.get(i['id'], str(hoje)) == str(hoje) else ''} | [{i['id']}]({i['url']}) | {i['desde']} | "
                       f"{i['procura']} | {i['licenca']} | {i['tamanho']} |" for i in itens] + [""]
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simular", action="store_true", help="mostra a nota e não grava nada")
    simular = ap.parse_args(argv).simular
    hoje = date.today()
    vistos = json.loads(VISTOS.read_text()) if VISTOS.exists() else {}
    achados, erros = buscar(hoje)
    novos = [i["id"] for itens in achados.values() for i in itens if i["id"] not in vistos]
    vistos |= {i: str(hoje) for i in novos}
    texto = nota(achados, vistos, hoje)
    if simular:
        print(texto)
    elif achados:                                 # tudo fora do ar: a nota da semana anterior fica
        NOTA.write_text(texto, encoding="utf-8")
        VISTOS.write_text(json.dumps(vistos, ensure_ascii=False, indent=0))
    print("novidades: " + json.dumps({"novos": novos, "listados": sum(map(len, achados.values())), "erros": erros}, ensure_ascii=False))
    return 1 if erros else 0


if __name__ == "__main__":
    raise SystemExit(main())
