"""
TSE (Tribunal Superior Eleitoral) electoral donations collector.

Downloads candidacy financial disclosure data from TSE's open data portal
and cross-references donors with public contracts to detect quid pro quo patterns.
"""

import asyncio
import csv
import io
import json
import logging
import zipfile
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import httpx

from compliance_agent.collectors.arquivos import abrir_banco
from compliance_agent.collectors.formato import valor_br
from compliance_agent.database.models import (
    Alerta, Contrato, DoacaoEleitoral, Empresa,
)
from compliance_agent.reporting.intel_base import moeda

logger = logging.getLogger(__name__)

# TSE open data URL pattern for candidate financial disclosures
TSE_URL_PATTERN = (
    "https://cdn.tse.jus.br/estatistica/sead/odsele/prestacao_contas/"
    "prestacao_de_contas_eleitorais_candidatos_{ano}.zip"
)


def _normalize_cpf_cnpj(value: str) -> str:
    """Strip formatting characters from CPF/CNPJ."""
    if not value:
        return ""
    return "".join(c for c in value if c.isdigit())


def _parse_date(value: str) -> Optional[date]:
    """Try to parse a date string in various formats."""
    if not value or not value.strip():
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


class _ArquivoRemoto(io.RawIOBase):
    """Lê do TSE só os trechos pedidos: o zip nacional tem 400-500 MB e o CSV do RJ, uns 3 MB dentro dele."""

    def __init__(self, url: str, cli: httpx.Client):
        self.url, self.cli, self.pos = url, cli, 0
        r = cli.head(url)
        r.raise_for_status()
        self.tam = int(r.headers["content-length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, desloc, de=0):
        self.pos = desloc + {0: 0, 1: self.pos, 2: self.tam}[de]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.tam:
            return 0
        r = self.cli.get(self.url, headers={"Range": f"bytes={self.pos}-{min(self.pos + len(b), self.tam) - 1}"})
        if r.status_code != 206:
            raise OSError(f"o TSE não devolveu o trecho pedido (HTTP {r.status_code})")
        b[:len(r.content)] = r.content
        self.pos += len(r.content)
        return len(r.content)


def _receitas(zf: zipfile.ZipFile, ano: int, uf: str):
    """Uma tupla por linha do arquivo de receitas do estado, mais as de candidato a presidente (arquivo BR).

    A mesma receita (SQ_RECEITA) vem em várias linhas quando tem vários itens, cada um com seu valor: todas somam."""
    nomes = {Path(n).name.lower(): n for n in zf.namelist()}
    for sufixo in (uf, "BR"):
        nome = nomes.get(f"receitas_candidatos_{ano}_{sufixo}.csv".lower())
        if nome is None:
            if sufixo == "BR":
                continue                                    # eleição municipal não tem candidato a presidente
            raise ValueError(f"TSE {ano}: o zip não traz as receitas de {uf}")
        with zf.open(nome) as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1", newline=""), delimiter=";"):
                cargo = (r.get("DS_CARGO") or "").strip()
                if sufixo == "BR" and "PRESIDENTE" not in cargo.upper():
                    continue
                doc = _normalize_cpf_cnpj(r.get("NR_CPF_CNPJ_DOADOR") or "")
                nome_doador = next((v for c in ("NM_DOADOR", "NM_DOADOR_RFB")
                                    if (v := (r.get(c) or "").strip()) and not v.startswith("#NULO")), None)
                data = _parse_date(r.get("DT_RECEITA") or "")
                yield (doc if len(doc) in (11, 14) else None, (nome_doador or "")[:300] or None,
                       (r.get("NM_CANDIDATO") or "").strip()[:300], cargo[:100], (r.get("SG_PARTIDO") or "").strip()[:20],
                       uf.upper(), valor_br(r.get("VR_RECEITA") or "") or 0.0, data and data.isoformat(), ano)


def importar_receitas(ano: int, uf: str = "RJ", db=None, abrir=None) -> dict:
    """Troca o ano inteiro de `doacoes_eleitorais` pelo que o TSE publica hoje. Leitura com menos da metade do que já havia é
    recusada. Até 29/12/2026 a 2ª doação do mesmo doador ao mesmo candidato era descartada (2024: R$ 352 mi de R$ 518 mi)."""
    if abrir is None:
        with httpx.Client(timeout=180, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as cli:
            remoto = io.BufferedReader(_ArquivoRemoto(TSE_URL_PATTERN.format(ano=ano), cli), 1 << 20)
            with zipfile.ZipFile(remoto) as zf:
                linhas = list(_receitas(zf, ano, uf))
    else:
        with zipfile.ZipFile(abrir) as zf:
            linhas = list(_receitas(zf, ano, uf))
    con = abrir_banco(db, timeout=300)
    try:
        antes = con.execute("SELECT count(*) FROM doacoes_eleitorais WHERE ano_eleicao=? AND uf=?", (ano, uf.upper())).fetchone()[0]
        if not linhas or len(linhas) < antes / 2:
            raise ValueError(f"TSE {ano}: vieram {len(linhas)} receitas e já havia {antes}")
        with con:
            con.execute("DELETE FROM doacoes_eleitorais WHERE ano_eleicao=? AND uf=?", (ano, uf.upper()))
            con.executemany("INSERT INTO doacoes_eleitorais (cpf_cnpj_doador,nome_doador,nome_candidato,cargo_candidato,partido,uf,"
                            "valor,data_doacao,ano_eleicao,created_at) VALUES (?,?,?,?,?,?,?,?,?,datetime('now'))", linhas)
    finally:
        con.close()
    return {"ano": ano, "antes": antes, "receitas": len(linhas), "valor": round(sum(x[6] for x in linhas), 2)}


async def baixar_doacoes_ano(ano: int, session=None, uf: str = "RJ") -> int:
    """Porta antiga (rota da API): devolve quantas receitas ficaram na base."""
    return (await asyncio.to_thread(importar_receitas, ano, uf))["receitas"]


def cruzar_doacoes_contratos(session) -> list[dict]:
    """
    Cross-reference electoral donors with companies holding public contracts.

    For each company CNPJ found in both DoacaoEleitoral and Contrato tables,
    creates an Alerta of type 'nomeacao_suspeita'.

    Args:
        session: SQLAlchemy session.

    Returns:
        List of dicts with {'titulo', 'severidade'} for newly created alerts.
    """
    novos_alertas = []

    try:
        # Get all CNPJ donors (only legal entities have 14-digit CNPJ)
        doacoes = (
            session.query(DoacaoEleitoral)
            .filter(
                DoacaoEleitoral.cpf_cnpj_doador.isnot(None),
                # CNPJ has 14 digits; CPF has 11
                DoacaoEleitoral.cpf_cnpj_doador.like("______________"),  # 14 chars
            )
            .all()
        )

        for doacao in doacoes:
            cnpj = doacao.cpf_cnpj_doador
            if not cnpj or len(cnpj) != 14:
                continue

            # Check if this CNPJ has contracts in our DB
            empresa = session.query(Empresa).filter_by(cnpj=cnpj).first()
            if not empresa:
                continue

            contratos = session.query(Contrato).filter_by(empresa_id=empresa.id).all()
            if not contratos:
                continue

            # Calculate total donations
            total_doacoes = (
                session.query(DoacaoEleitoral)
                .filter_by(cpf_cnpj_doador=cnpj)
                .all()
            )
            soma_doacoes = sum(d.valor or 0 for d in total_doacoes)
            soma_contratos = sum(c.valor_total or 0 for c in contratos)

            severidade = "alta" if soma_doacoes > 50_000 else "média"

            titulo = (
                f"Doação eleitoral × contrato público — "
                f"{empresa.razao_social} (CNPJ {cnpj})"
            )

            # Avoid duplicate alerts
            existe = session.query(Alerta).filter_by(titulo=titulo[:300]).first()
            if existe:
                continue

            candidatos = list({d.nome_candidato for d in total_doacoes if d.nome_candidato})
            anos = list({d.ano_eleicao for d in total_doacoes if d.ano_eleicao})

            alerta = Alerta(
                tipo="nomeacao_suspeita",
                severidade=severidade,
                titulo=titulo[:300],
                descricao=(
                    f"A empresa '{empresa.razao_social}' (CNPJ {cnpj}) realizou doações "
                    f"eleitorais totalizando R$ {moeda(soma_doacoes)} para candidatos "
                    f"({', '.join(str(a) for a in anos)}) e possui {len(contratos)} "
                    f"contrato(s) com o governo no valor total de R$ {moeda(soma_contratos)}. "
                    f"Candidatos beneficiados: {', '.join(candidatos[:5])}."
                ),
                evidencias=json.dumps(
                    {
                        "cnpj": cnpj,
                        "empresa": empresa.razao_social,
                        "soma_doacoes": soma_doacoes,
                        "soma_contratos": soma_contratos,
                        "n_contratos": len(contratos),
                        "candidatos": candidatos[:10],
                        "anos_eleicao": anos,
                    },
                    ensure_ascii=False,
                    default=str,
                ),
                empresa_id=empresa.id,
            )
            session.add(alerta)
            novos_alertas.append({"titulo": titulo[:300], "severidade": severidade})

        session.commit()
        logger.info(f"cruzar_doacoes_contratos: {len(novos_alertas)} alertas criados.")

    except Exception as exc:
        logger.error(f"Erro em cruzar_doacoes_contratos: {exc}")
        session.rollback()

    return novos_alertas


if __name__ == "__main__":
    import sys
    if sys.argv[1:]:
        anos = [int(a) for a in sys.argv[1:]]
    else:                                                   # a última eleição que já tem prestação de contas no ar
        ultimo = date.today().year - date.today().year % 2
        anos = [next(a for a in (ultimo, ultimo - 2)
                     if httpx.head(TSE_URL_PATTERN.format(ano=a), timeout=60).status_code == 200)]
    for a in anos:
        print(json.dumps(importar_receitas(a), ensure_ascii=False), flush=True)
    from compliance_agent.providers.eleitoral_providers import espelhar
    print(json.dumps(espelhar(), ensure_ascii=False), flush=True)
