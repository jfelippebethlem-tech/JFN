# -*- coding: utf-8 -*-
"""Pessoas físicas pagas pela UERJ, pela UENF e pela FAPERJ × folha do Estado × candidatos, SÓ EM AGREGADO (dono, 29/12/2026).

Quem é quem: a Ordem Bancária paga direto à pessoa traz o CPF inteiro; a folha do Estado (GESPERJ) mostra os dígitos 4 a 9; o TSE, o CPF
inteiro (menos em 2024). Vínculo só com CPF E nome; nome igual com CPF diferente é outra pessoa. Nome e CPF ficam na memória: o que sai
são contagens. A natureza de cada Ordem Bancária (bolsa, diária, serviço) é INDISPONÍVEL (NL e NE dessas unidades não foram colhidas):
«recorrente» = a mesma pessoa paga em 3 meses ou mais. A bolsa paga a «credor genérico» não traz quem recebeu e fica de fora."""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

from compliance_agent.bolsas_universidades import DESDE, ORGAOS
from compliance_agent.collectors.arquivos import abrir_banco, dir_dados
from compliance_agent.dominio.pagamento import ob_paga_sql
from compliance_agent.pcrj.nomes import normalizar

RECORRENTE = 3                                  # meses distintos
_UNIVERSIDADES = ("FUNDACAO UNIVERSIDADE DO ESTADO RJ", "UNIVERSIDADE EST DO NORTE FLUMINENSE DARCY RIBEIRO")
_CONFIANCA = re.compile(r"REITOR|DIRETOR|ASSESSOR|CHEFE|COORDENADOR|SECRET[AÁ]RI|SUPERINTENDENTE|PREFEITO", re.I)
_FAIXAS = ((3, 6), (7, 12), (13, 24), (25, 36), (37, 10_000))


def candidatos_por_cpf(pasta: Path) -> tuple[dict[str, set], list[int]]:
    """CPF inteiro → {(nome, ano, resultado)}, dos arquivos do TSE em cache; e os anos que trazem CPF."""
    out: dict[str, set] = defaultdict(set)
    anos = set()
    for f in sorted(pasta.glob("consulta_cand_*_RJ.csv")):
        with open(f, encoding="latin-1", newline="") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                cpf = (r.get("NR_CPF_CANDIDATO") or "").strip()
                if len(cpf) == 11 and cpf.isdigit():
                    ano = int(r["ANO_ELEICAO"])
                    anos.add(ano)
                    out[cpf].add((normalizar(r["NM_CANDIDATO"]), ano, (r.get("DS_SIT_TOT_TURNO") or "").strip()))
    return out, sorted(anos)


def recebedores(con) -> dict[tuple[str, str], dict]:
    """{(órgão, CPF): {nomes, meses}} das Ordens Bancárias PAGAS direto a pessoa física."""
    out: dict[tuple[str, str], dict] = {}
    for ug, cpf, nome, mes in con.execute(
            f"SELECT ug_emitente, credor, nome_credor, data_emissao_iso FROM ob_orcamentaria_siafe "
            f"WHERE ug_emitente IN ({','.join('?' * len(ORGAOS))}) AND exercicio>=? AND length(credor)=11 AND credor NOT GLOB '*[^0-9]*' "
            f"AND {ob_paga_sql(con)}", (*ORGAOS, DESDE)):
        d = out.setdefault((ORGAOS[ug], cpf), {"nomes": set(), "meses": set()})
        d["nomes"].add(normalizar(nome))
        d["meses"].add((mes or "")[:7])
    return out


def na_folha(con, cpfs: set[str]) -> dict[str, list[tuple]]:
    """6 dígitos visíveis → [(nome, competência, órgão)] na folha do Estado, só dos CPFs pedidos."""
    mascaras = sorted({f"XX{c[3:9]}XXX" for c in cpfs})
    out: dict[str, list] = defaultdict(list)
    for i in range(0, len(mascaras), 900):
        lote = mascaras[i:i + 900]
        for mascara, nome, comp, orgao in con.execute(
                f"SELECT cpf, nome, competencia, orgao_nome FROM registros_folha "
                f"WHERE cpf IN ({','.join('?' * len(lote))}) AND fonte='gesperj_estado'", lote):
            out[mascara[2:8]].append((normalizar(nome), comp, orgao))
    return out


def cruzar_recebedores(rec: dict, folha: dict, cand: dict, competencias: set[str]) -> list[dict]:
    """Uma linha de contagens por órgão."""
    saida = []
    for orgao in sorted({o for o, _ in rec}):
        c, anos, faixas, maior = Counter(), Counter(), Counter(), 0
        for (o, cpf), d in rec.items():
            if o != orgao:
                continue
            c["pessoas"] += 1
            n = len(d["meses"])
            if n < RECORRENTE:
                continue
            c["recorrentes"] += 1
            maior = max(maior, n)
            faixas[next(f"{a} a {b}" if b < 10_000 else f"{a} ou mais" for a, b in _FAIXAS if a <= n <= b)] += 1
            salario = [(comp, org) for nome, comp, org in folha.get(cpf[3:9], ()) if nome in d["nomes"]]
            juntos = {comp for comp, _ in salario} & d["meses"]
            c["com_salario_no_estado"] += bool(salario)
            c["salario_no_mesmo_mes"] += bool(juntos)
            c["salario_da_propria_universidade_no_mesmo_mes"] += any(
                comp in juntos and org in _UNIVERSIDADES for comp, org in salario)
            c["pagos_em_mes_com_folha_lida"] += bool(d["meses"] & competencias)
            candidaturas = {ano for nome, ano, _ in cand.get(cpf, ()) if nome in d["nomes"]}
            c["foram_candidatos"] += bool(candidaturas)
            anos.update(candidaturas)
        saida.append({"orgao": orgao, **{k: c[k] for k in ("pessoas", "recorrentes", "pagos_em_mes_com_folha_lida", "com_salario_no_estado",
                                                           "salario_no_mesmo_mes", "salario_da_propria_universidade_no_mesmo_mes",
                                                           "foram_candidatos")},
                      "candidaturas_por_ano": {str(a): k for a, k in sorted(anos.items())},
                      "meses_recebendo": dict(faixas), "maior_numero_de_meses": maior})
    return saida


def cargos_de_confianca(con, cand: dict) -> dict:
    """Comissionados e cargos de direção/assessoramento da UERJ e da UENF, na última competência completa × candidatos."""
    comps = dict(con.execute("SELECT competencia, count(*) FROM registros_folha WHERE fonte='gesperj_estado' GROUP BY 1"))
    if not comps:
        return {"competencia": None}
    comp = max(c for c, n in comps.items() if n >= 0.9 * max(comps.values()))     # o mês em carga não conta
    por_cpf6: dict[str, list] = defaultdict(list)
    for cpf, itens in cand.items():
        por_cpf6[cpf[3:9]].extend(itens)
    pessoas: dict[tuple, set] = {}
    for mascara, nome, orgao, cargo, vinculo in con.execute(
            "SELECT cpf, nome, orgao_nome, cargo, vinculo FROM registros_folha WHERE fonte='gesperj_estado' AND competencia=? "
            "AND orgao_nome IN (?,?)", (comp, *_UNIVERSIDADES)):
        if vinculo == "CARGO COMISSAO" or _CONFIANCA.search(cargo or ""):
            pessoas.setdefault((orgao, mascara, normalizar(nome)), set()).add(cargo or "")
    c, cargos, anos, resultados, sem_cpf = Counter(), Counter(), Counter(), Counter(), 0
    for (orgao, mascara, nome), meus in pessoas.items():
        c[orgao] += 1
        digitos = re.sub(r"\D", "", mascara or "")
        if len(digitos) != 6:
            sem_cpf += 1
            continue
        achou = [(ano, res) for n, ano, res in por_cpf6.get(digitos, ()) if n == nome]
        if achou:
            c["candidatos"] += 1
            cargos.update(meus)
            anos.update({a for a, _ in achou})
            resultados.update(res or "sem resultado publicado" for _, res in set(achou))
    return {"competencia": comp, "pessoas": len(pessoas), "por_orgao": {o: c[o] for o in _UNIVERSIDADES if c[o]},
            "sem_cpf_na_folha": sem_cpf, "foram_candidatos": c["candidatos"], "cargos_dos_candidatos": dict(cargos.most_common()),
            "candidaturas_por_ano": {str(a): k for a, k in sorted(anos.items())}, "resultados": dict(resultados.most_common())}


def montar(con=None, pasta_tse: Path | None = None) -> dict:
    fechar, con = con is None, con or abrir_banco()
    try:
        cand, anos = candidatos_por_cpf(pasta_tse or dir_dados() / "tse_cache")
        rec = recebedores(con)
        competencias = {r[0] for r in con.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte='gesperj_estado'")}
        folha = na_folha(con, {cpf for _, cpf in rec})
        return {"recebedores": cruzar_recebedores(rec, folha, cand, competencias), "cargos_de_confianca": cargos_de_confianca(con, cand),
                "folha_competencias": sorted(competencias), "tse_anos_com_cpf": anos, "recorrente_a_partir_de_meses": RECORRENTE,
                "fonte": "SIAFE-Rio (Ordens Bancárias pagas a CPF), folha do Estado (GESPERJ) e candidaturas do TSE",
                "ressalva": "Indício, não acusação: receber da universidade ou da FAPERJ e ter salário no mesmo mês pode ser lícito "
                            "(auxílio, diária, bolsa com acúmulo permitido). A natureza de cada pagamento é INDISPONÍVEL. A folha só existe "
                            "nas competências listadas; fora delas o salário é INDISPONÍVEL, não zero. Quanto tempo cada aluno recebe a "
                            "bolsa permanência é INDISPONÍVEL: ela é paga em lote, sem a relação."}
    finally:
        if fechar:
            con.close()
