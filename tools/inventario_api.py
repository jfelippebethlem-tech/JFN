"""Inventário automático da forma das rotas do painel (PLANO-MESTRE-20261129 §1.1 e §7.2).

Para cada aba do painel antigo (`data/o76_abas.json`, auditoria O7.6) chama cada rota GET já sondada com 200 no
servidor local e grava a FORMA da resposta: KPIs escalares do topo e cada lista de objetos (caminho, nº de linhas,
campos com tipo inferido e o operador de filtro que o painel novo deve oferecer). O painel novo (`~/jfn-site`,
`src/painel/registro.js`) gera colunas e filtros daqui — não se escrevem 68 vistas à mão.

Privacidade: nenhum VALOR é gravado (só tipo, contagem de distintos e se há vazio) — a saída pode ir para o repo do
site sem carregar CPF/nome. Rotas com efeito colateral possível (`nao_sondada`) não são chamadas.

Uso:  PYTHONPATH=. .venv/bin/python tools/inventario_api.py [--base http://127.0.0.1:8000] [--so ROTA ...]
Saída: data/painel_inventario.json
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ENTRADA = RAIZ / "data" / "o76_abas.json"
SAIDA = RAIZ / "data" / "painel_inventario.json"

_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+)?|^\d{2}/\d{2}/\d{4}")
_CNPJ = re.compile(r"^\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}$")
_CPF = re.compile(r"^[\d*•x.]{3}\.?[\d*•x]{3}\.?[\d*•x]{3}-?[\d*•x]{2}$", re.I)
# "total"/"soma" sozinhos são contagem (eventos_total), não dinheiro
_MOEDA = re.compile(r"valor|pago|empenh|liquid|montante|preco|preço|r\$|saldo|repasse|bruto|gasto|_rs$|reais", re.I)
_CAT_NOME = re.compile(r"orgao|órgão|^ug$|_ug$|modalidade|esfera|grau|estado|status|situa|tipo|fonte|motor|setor|uf|"
                       r"municip|classe|nivel|nível|categoria|natureza|funcao|função|poder|regiao|região|ano|exercicio", re.I)
MAX_CAT = 40           # até 40 valores distintos numa amostra = categoria (lista facetada com contagem)


def _tipo_valor(v) -> str:
    if v is None:
        return "nulo"
    if isinstance(v, bool):
        return "booleano"
    if isinstance(v, (int, float)):
        return "numero"
    if isinstance(v, str):
        s = v.strip()
        if _CNPJ.match(s):
            return "cnpj"
        if _CPF.match(s):
            return "cpf"
        if _DATA.match(s):
            return "data"
        return "texto"
    if isinstance(v, list):
        return "lista"
    if isinstance(v, dict):
        return "objeto"
    return "outro"


def _campo(nome: str, valores: list) -> dict:
    tipos = {}
    for v in valores:
        t = _tipo_valor(v)
        tipos[t] = tipos.get(t, 0) + 1
    vazios = tipos.pop("nulo", 0) + sum(1 for v in valores if isinstance(v, str) and not v.strip())
    tipo = max(tipos, key=tipos.get) if tipos else "nulo"
    distintos = len({json.dumps(v, sort_keys=True, ensure_ascii=False) for v in valores if v not in (None, "")})
    if tipo == "numero" and _MOEDA.search(nome):
        tipo = "moeda"
    elif tipo == "texto" and (distintos <= MAX_CAT and len(valores) >= 10 or _CAT_NOME.search(nome) and distintos <= 200):
        tipo = "categoria"
    elif tipo == "numero" and re.search(r"^ano$|exercicio|competencia", nome, re.I):
        tipo = "categoria"
    filtro = {"texto": "texto", "categoria": "facetas", "moeda": "faixa_histograma", "numero": "faixa_histograma",
              "data": "linha_do_tempo", "cnpj": "entidade", "cpf": "entidade_mascarada", "booleano": "tres_estados",
              "lista": "contem", "objeto": "detalhe", "nulo": "nenhum", "outro": "texto"}[tipo]
    return {"tipo": tipo, "filtro": filtro, "distintos": distintos, "vazios": vazios}


def _listas(obj, caminho="$", prof=0, out=None):
    """Toda lista de objetos até profundidade 4 (a principal costuma ser a maior)."""
    out = [] if out is None else out
    if prof > 4:
        return out
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if dicts and len(dicts) >= len(obj) * 0.8:
            chaves: dict[str, list] = {}
            for x in dicts[:2000]:
                for k in x:
                    chaves.setdefault(k, [])
            for k in chaves:
                chaves[k] = [x.get(k) for x in dicts[:2000]]
            out.append({"caminho": caminho, "linhas": len(obj),
                        "campos": {k: _campo(k, vs) for k, vs in chaves.items()}})
            for k in chaves:                                   # listas aninhadas (ex.: itens dentro do caso)
                amostra = next((x.get(k) for x in dicts if isinstance(x.get(k), (list, dict))), None)
                if amostra is not None:
                    _listas(amostra, f"{caminho}[].{k}", prof + 1, out)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (list, dict)):
                _listas(v, f"{caminho}.{k}", prof + 1, out)
    return out


_NOME_PRINCIPAL = re.compile(r"^(achados|itens|linhas|casos|resultados|lista|dados|registros|rows|items)$", re.I)


def ordem_lista(x: dict) -> tuple:
    """Lista principal = a mais RASA, depois a de nome de lista de resultado (achados/itens/linhas…), depois a maior.
    Só o tamanho elegia `indeterminados.discrepancias_de_salto` (40) no lugar de `achados` (2) no sobrepreço; nome
    antes da profundidade elegia `orgaos[].problemas[].achados` (1) no lugar de `orgaos` (80) na Comissão."""
    ultimo = x["caminho"].split(".")[-1].rstrip("[]")
    return (x["caminho"].count("."), 0 if _NOME_PRINCIPAL.match(ultimo) else 1, -x["linhas"])


def _kpis(obj) -> dict:
    if not isinstance(obj, dict):
        return {}
    return {k: _campo(k, [v])["tipo"] for k, v in obj.items() if not isinstance(v, (list, dict))}


def sondar(base: str, rota: str, teto: float = 60.0) -> dict:
    t0 = time.monotonic()
    req = urllib.request.Request(base + rota, headers={"Accept": "application/json", "X-JFN-Lente": "todos"})
    try:
        with urllib.request.urlopen(req, timeout=teto) as r:
            corpo = r.read()
            status, ctype = r.status, r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return {"status": e.code, "seg": round(time.monotonic() - t0, 2)}
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:  # rede, teto, socket
        return {"status": None, "erro": type(e).__name__, "seg": round(time.monotonic() - t0, 2)}
    out = {"status": status, "seg": round(time.monotonic() - t0, 2), "bytes": len(corpo), "content_type": ctype}
    if "json" not in ctype:
        out["formato"] = "arquivo" if not ctype.startswith("text/html") else "html"
        return out
    try:
        dado = json.loads(corpo)
    except ValueError:
        out["formato"] = "json_invalido"
        return out
    ls = sorted(_listas(dado), key=ordem_lista)
    out.update({"formato": "json", "kpis": _kpis(dado), "listas": ls,
                "principal": ls[0]["caminho"] if ls else None})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--so", nargs="*", help="só estas rotas (teste)")
    a = ap.parse_args()
    o76 = json.loads(ENTRADA.read_text(encoding="utf-8"))
    rotas: dict[str, dict] = {}
    abas = {}
    for aba in o76["abas"]:
        abas[aba["id"]] = {"rotulo": aba["rotulo"], "esfera": aba["esfera"], "classe": aba["classe"],
                           "arquivada": aba.get("arquivada"), "rotas": [r["rota"] for r in aba["rotas"]]}
        for r in aba["rotas"]:
            rotas.setdefault(r["rota"], {"nao_sondada": r.get("nao_sondada"), "status_o76": r.get("status"), "abas": []})
            rotas[r["rota"]]["abas"].append(aba["id"])
    alvo = [k for k, v in rotas.items() if not v["nao_sondada"] and v["status_o76"] == 200]
    if a.so:
        alvo = [k for k in alvo if k in a.so]
    for i, rota in enumerate(alvo, 1):
        rotas[rota]["forma"] = sondar(a.base, rota)
        f = rotas[rota]["forma"]
        print(f"[{i}/{len(alvo)}] {f.get('status')} {f.get('seg')}s {rota} → {f.get('principal')}", flush=True)
    res = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "fonte": f"{ENTRADA.name} + GET {a.base}",
           "nota": "só tipos/contagens, nenhum valor; rota nao_sondada não é chamada", "abas": abas, "rotas": rotas}
    if a.so:
        print(json.dumps({k: rotas[k] for k in alvo}, ensure_ascii=False, indent=1)[:6000])
        return 0
    SAIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for k in alvo if rotas[k]["forma"].get("status") == 200)
    print(f"gravado {SAIDA} — {ok}/{len(alvo)} rotas com 200")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
