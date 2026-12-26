# -*- coding: utf-8 -*-
"""INSS não retido porque «o serviço é prestado pelos próprios sócios», quando quem trabalhou não é sócio (26/12/2026). Sem IA.

A contratante retém 11% da nota de serviço por cessão de mão de obra (Lei 8.212/1991, art. 31; IN RFB 2.110/2022, arts. 110 e 112,
XXIII para a saúde). O art. 115, III, dispensa só o serviço de profissão regulamentada prestado «pessoalmente pelos sócios, sem o
concurso de empregados ou de outros contribuintes individuais». Aqui a declaração do processo é confrontada com a folha ou escala
do MESMO processo e com o quadro da Receita, o de hoje e o já visto (defesa do quadro desatualizado).

  forte        menos de 10% de quem trabalhou é ou foi sócio, e o quadro é pequeno perto da equipe
  a_conferir   parte é sócia, ou o quadro tem tamanho comparável ao da equipe (VORR: 33 sócios): pode ser mesmo dos médicos

Sociedade em conta de participação é defesa comum (`scp`): pelo art. 991 do Código Civil a atividade é exercida só pelo sócio
ostensivo, e o participante não entra no quadro. `teto_retencao` é 11% do bruto: NÃO é prejuízo, pois a retenção antecipa
tributo que a empresa pode ter recolhido, e material pode sair da base. Falta provar a cessão de mão de obra.

Quem chama: `pessoas_tac ler` guarda o que cada peça diz (`tac_socios`); `pessoas_tac cruzar` junta com as pessoas lidas e grava em
data/pessoas_tac.json; `quadro_ilicito.filtrar` entrega por empresa ou por processo.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable

from compliance_agent.identidade_pessoa import normalizar_nome

MIN_PESSOAS = 5         # com menos gente lida, a peça pode ser só um recorte da equipe
POUCOS = 0.10
QUADRO_DE_EQUIPE = 1 / 3  # sócios sobre pessoas: daí para cima é empresa de médicos, e a peça lida pode ser outro recorte
SEM_RETENCAO = 0.95     # 1,2% de IR deixa 98,8%; com os 11% a empresa recebe no máximo 89%
FOLGA = 1.02            # acima do bruto publicado o processo pagou também outra coisa: não dá para saber se houve retenção
RESSALVA = ("Indício a apurar, não acusação. O valor é o teto da retenção (11% do bruto), não prejuízo: a empresa pode ter recolhido o "
            "INSS por conta própria, e material pode sair da base. Falta provar a cessão de mão de obra. A escala é previsão: só a folha "
            "mostra presença.")
_RX = (("aceite", re.compile(r"CONSIDERANDO A DECLARACAO DE SOCIOS.{0,120}NAO RETENCAO")),
       ("scp", re.compile(r"SOCIOS? PARTICIPANTES?.{0,120}CONTA DE PARTICIPACAO")),
       ("declara", re.compile(r"PRESTAD\w+ (?:PESSOALMENTE |EXCLUSIVAMENTE )?PEL\w+ (?:PROPRIOS )?SOCIOS")))


def declaracao(texto: str) -> str | None:
    t = normalizar_nome(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", texto or ""))
    return next((tipo for tipo, rx in _RX if rx.search(t)), None)


def alvos(fonte: sqlite3.Connection, pagos: Iterable[tuple]) -> list[dict]:
    """`pagos` = (processo, cnpj_raiz, empresa, pago à empresa), de `tac_alvo`. O bruto é a soma dos termos publicados; termo
    republicado com o mesmo número e valor conta uma vez."""
    from compliance_agent.dominio import processo_id as PID
    termos = defaultdict(set)
    for proc, numero, valor in fonte.execute("SELECT processo, numero_tac, valor FROM doerj_tac WHERE processo <> '' AND valor > 0"):
        termos[PID.chave_processo(proc)].add((numero, valor))
    return [{"processo": p, "cnpj_raiz": raiz, "empresa": nome, "bruto": round(sum(v for _, v in termos[p]), 2), "pago": float(pago)}
            for p, raiz, nome, pago in pagos if p in termos]


def _texto(empresa: str, quem: int, socias: int, presenca: bool, scp: bool) -> str:
    peca = "na folha de ponto" if presenca else "na escala"
    s = (f"Indício: o INSS não foi retido porque o serviço seria prestado pelos próprios sócios, mas, de {quem} pessoas {peca}, "
         f"{socias or 'nenhuma'} {'é sócia' if socias < 2 else 'são sócias'} da {empresa} na Receita.")
    return s + (" A empresa alega sociedade em conta de participação." if scp else "")


def _socios(fonte: sqlite3.Connection, raiz: str) -> set[str]:
    linhas = fonte.execute("SELECT doc_socio FROM socios_receita WHERE cnpj_basico = ? UNION SELECT doc_socio FROM socio_historico "
                           "WHERE cnpj_basico = ?", (raiz, raiz))
    return {m[1] for (d,) in linhas if (m := re.fullmatch(r"\*{3}(\d{6})\*{2}", d or ""))}


def cruzar(fonte: sqlite3.Connection, alvos: Iterable[dict], pecas: Iterable[tuple], pessoas: Iterable[tuple]) -> dict:
    """`alvos` = {processo, cnpj_raiz, empresa, bruto, pago}: `pago` é só a OB à empresa.
    `pecas` = (processo, doc_id, o que diz: ver `declaracao`); `pessoas` = (processo, doc_id, cpf6, peca), como em `tac_pessoa`."""
    diz, gente, folha = defaultdict(lambda: defaultdict(set)), defaultdict(set), set()
    for proc, doc, tipo in pecas:
        diz[proc][tipo].add(doc)
    for proc, _doc, cpf6, peca in pessoas:
        if peca in ("folha", "escala"):
            gente[proc].add(cpf6)
            if peca == "folha":
                folha.add(proc)
    itens, sem_pessoas, sem_quadro, nao_fecha = [], 0, 0, 0
    for a in alvos:
        p = a["processo"]
        d = diz.get(p, {})
        if not (d.get("declara") or d.get("aceite")) or a["pago"] < SEM_RETENCAO * a["bruto"]:
            continue
        if a["pago"] > FOLGA * a["bruto"]:
            nao_fecha += 1
            continue
        quem, quadro = gente.get(p, set()), _socios(fonte, a["cnpj_raiz"])
        if len(quem) < MIN_PESSOAS:
            sem_pessoas += 1
            continue
        if not quadro:
            sem_quadro += 1
            continue
        socias = len(quem & quadro)
        if socias == len(quem):
            continue
        nivel = "forte" if socias < POUCOS * len(quem) and len(quadro) < QUADRO_DE_EQUIPE * len(quem) else "a_conferir"
        itens.append({**a, "nivel": nivel, "pessoas": len(quem), "socias": socias,
                      "quadro": len(quadro), "presenca": p in folha, "scp": bool(d.get("scp")),
                      "docs": sorted(d.get("declara", set()) | d.get("aceite", set())), "teto_retencao": round(a["bruto"] * 0.11, 2),
                      "texto": _texto(a["empresa"], len(quem), socias, p in folha, bool(d.get("scp")))})
    itens.sort(key=lambda x: (x["nivel"] != "forte", -x["bruto"]))
    return {"itens": itens, "sem_pessoas": sem_pessoas, "sem_quadro": sem_quadro, "nao_fecha": nao_fecha, "ressalva": RESSALVA}
