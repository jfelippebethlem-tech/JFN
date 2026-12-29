# -*- coding: utf-8 -*-
"""Folha do Ministério Público do RJ (Resolução CNMP 115): membros e servidores, ativos e inativos, e pensionistas, por mês.

29/12/2026: «404 em todo formato» era erro nosso, não da fonte. O portal junta mês e ano sem barra (`/servidores/102026?tipoFunc=MATIV`);
tentávamos `/2026/10`. O endereço, o tipo e o acesso público são lidos da própria página, então troca de senha do portal não nos para.
A fonte publica desde 2012; coletamos desde 2020 (dono 27/11/2026: «desde 2020»). Não traz CPF: cruzamento por nome é pista."""
from __future__ import annotations

import json
import re

import httpx

from compliance_agent.collectors.folha_mes import coletar_meses, meses

_PAGINA = "https://transparencia.mprj.mp.br/contracheque/remuneracao-de-todos-os-membros-ativos"
_FONTE = "mprj_cnmp115"
_ORGAO = ("MPRJ", "Ministério Público do Estado do RJ")
TIPOS = {"MATIV": "Membro ativo", "SATIV": "Servidor ativo", "MINAT": "Membro inativo", "SINAT": "Servidor inativo", "PENSI": "Pensionista"}
_VERBAS = {"remuneracaoCargoEfetivo": "Remuneração do cargo efetivo", "outrasVerbasRemuneratorias": "Outras verbas remuneratórias",
           "cargoEmComissao": "Função de confiança ou cargo em comissão", "gratificacaoNatalina": "13 salário", "ferias": "Férias (1/3)",
           "abonoDePermanencia": "Abonos e complementos", "indenizacoes": "Auxílios e indenizações", "retroativos": "Outras vantagens"}


def _abrir(cli: httpx.Client) -> str:
    """Endereço das consultas; deixa o cliente com o acesso público que a página usa."""
    cli.headers.pop("Authorization", None)
    m = re.search(r"portletInstance: JSON\.parse\('(\{.*?\})'\)", cli.get(_PAGINA).text)
    if not m:
        raise ValueError("a página do MPRJ mudou: não achei a configuração da consulta")
    cfg = json.loads(m.group(1))
    basico = cfg["tokenBasic"].removeprefix("Basic ").strip()
    r = cli.post(cfg["endpointToken"], headers={"Authorization": f"Basic {basico}"}, data={"grant_type": "client_credentials"})
    r.raise_for_status()
    cli.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    return cfg["endpoint"]


def linhas(dados: dict, tipo: str) -> list[dict]:
    recs = dados.get("servidores") or []
    if len(recs) != int(dados.get("total_de_registros") or 0):
        raise ValueError(f"{tipo}: vieram {len(recs)} de {dados.get('total_de_registros')}")
    return [{"nome": str(r["nome"]).strip(), "matricula": str(r.get("matricula") or ""), "cargo": str(r.get("cargo") or "").strip(),
             "vinculo": TIPOS[tipo], "bruto": float(r["totalBruto"] or 0), "liquido": float(r["liquido"] or 0),
             "abonos": float(r.get("abonoDePermanencia") or 0), "descontos": float(r.get("descontos") or 0),
             "verbas": {rot: float(r.get(k) or 0) for k, rot in _VERBAS.items() if r.get(k)},
             "verbas_descontos": {"Desconto Excedente": float(r.get("teto") or 0)}} for r in recs]


def coletar(max_meses: int = 12, desde: str = "2020-01") -> dict:
    with httpx.Client(verify=False, timeout=90, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as cli:
        base = _abrir(cli)

        def baixar(comp: str) -> list[dict]:
            regs, vazios = [], []
            for tipo in TIPOS:
                for _ in range(5):                   # 29/12/2026: com a máquina carregada, a 2ª resposta também passava dos 30 s
                    r = cli.get(f"{base}{comp[5:7]}{comp[:4]}", params={"tipoFunc": tipo})
                    if r.status_code != 401:
                        break
                    _abrir(cli)                      # o acesso público vence em 30 segundos
                r.raise_for_status()
                novas = linhas(r.json(), tipo)
                regs += novas
                vazios += [] if novas else [tipo]
            if regs and vazios:
                raise ValueError(f"publicado só em parte (sem {', '.join(vazios)})")
            return regs
        return coletar_meses(_FONTE, _ORGAO, meses(desde), baixar, max_meses)


if __name__ == "__main__":
    print(json.dumps(coletar(), ensure_ascii=False, indent=1))
