# -*- coding: utf-8 -*-
"""Empresas que cotaram na mesma pesquisa de preços têm o mesmo dono, sala, telefone ou e-mail.

ORIGEM (31/12/2026). Três casos lidos à mão contavam como «sem regra que os pegue»: Mundial de Ginástica (SEI-300001/001837/2025),
Florescer pelo Esporte (SEI-300002/000431/2024) e 2Live × Ablink (SEI-270003/002432/2024). O detector P2
(`detectores/p2_cotacoes_combinadas`, com as cotações montadas por `sei/cotacoes_acervo`) acende nos três, mas só era chamado pela
avaliação do processo na VM-1: a dos três é de novembro, anterior à leitura de caderno e de sócios (26/12/2026), e o resultado não ia
para a perícia. Aqui o mesmo detector passa pelo acervo inteiro, e o que ele acha é publicado como as demais regras.

SINAL. Um por processo, com o grau do P2: `forte` quando as duas cotam o mesmo item ou em documentos próprios, com sócio que já estava nas
duas empresas no ano do processo, ou a mesma sala, telefone ou e-mail; `medio` quando a disputa pelo mesmo item não está demonstrada ou a
data de entrada do sócio não consta, e quando duas filiais do mesmo CNPJ contam como cotações distintas.

MEDIÇÃO (31/12/2026, 41.300 pastas, com o texto das três máquinas; 3.215 processos com duas ou mais cotantes): 22 achados, 7 fortes, todos
abertos nos autos. A primeira passada dava 100, e cada família de falso está cortada abaixo, com o número SEI ao lado. O que é cotação de um só
fornecedor não entra na conta.
"""
from __future__ import annotations

import re
import sqlite3

from compliance_agent.detectores.base import ANCORAS
from compliance_agent.detectores.p2_cotacoes_combinadas import P2CotacoesCombinadas
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.sei import cotacoes_acervo as CA

ID = "cotantes_ligados"
_CONTATO = re.compile(r": (?:\S+@\S+|\d{8,13})(?= \(|$)")          # o telefone e o e-mail podem ser de uma pessoa: fica o tipo do vínculo
# preço tirado de contrato já assinado, da internet ou de painel público: ninguém foi consultado (080002/015831/2026, «Contrato 209/2025 SIMILAR»)
_PRECO_PUBLICO = re.compile(r"contratos?\b|\bsiga\b|\bpncp\b|internet|portal de compras|painel|banco de pre[çc]os|termo aditivo|processo|\brapp\b", re.I)
# caderno de um proponente só: o outro CNPJ é a sócia, a filial ou quem deu o atestado (Nova Linea e a controladora, em 11 processos da
# UERJ, ex.: 260007/002118/2026), ou a dona do registro na Anvisa (260007/000203/2025). «Pesquisa de Preços» com várias empresas é contrato de
# outro órgão ou Diário (500001/000262/2023, 150001/005709/2026). Vale o caderno que junta cotações pedidas
_CADERNO = re.compile(r"cota[çc]|or[çc]amento|fornecedores|propostas comerciais", re.I)
_CADERNO_NAO = re.compile(r"habilita|original das propostas|declara[çc]", re.I)
_CONSORCIO = re.compile(r"^\s*cons[óo]rcio\b|\bSPE\b", re.I)       # LPM e o consórcio LPM-7LAN (350003/002731/2025) não se dizem concorrentes
# relatório do painel federal com os lances de um pregão antigo, sob o título «Cotação» (270006/010411/2025, 97627877)
_PAINEL = re.compile(r"compras governamentais.{0,80}fornecedor vencedor", re.I | re.S)
_IDENTICO = re.compile(r"(telefone|e-mail|endereço) idêntico entre (\d{14}) e (\d{14})")
_CAMPO = {"telefone": "telefone", "e-mail": "email", "endereço": "endereco"}
_NIVEL = {v: k for k, v in ANCORAS.items()}


# quem PEDIU a cotação aparece nela com CNPJ, e o contato dela cola no do fornecedor: a OSC em 310003/003519/2022 e 300001/000079/2026
_DESTINO = re.compile(r"(?:\b[Pp]ara|\bPARA|\b[Cc]liente|\bCLIENTE|\bA/[Cc]|[Ss]olicitado por|(?<!\w)À|\bA[Oo])\s*:?\s+(?!.*(?:LTDA|Ltda|EIRELI))[A-ZÀ-Ü][^\d]{4,110}(?:CNPJ|Cnpj|CNPJ/CPF)[^\d]{0,12}$", re.S)
_COMUNS = frozenset("instituto associacao centro grupo empresa comercio comercial distribuidora construtora servicos medico medica clinica".split())
_ENTRADAS = re.compile(r"entradas em (\d{8}) e (\d{8})")


def _e_cotacao(c: dict) -> bool:
    ev = str(c.get("evidencia") or "")
    if _PRECO_PUBLICO.search(ev) or _CADERNO_NAO.search(ev) or _CONSORCIO.search(str(c.get("razao") or "")):
        return False
    return not c.get("de_caderno") or bool(_CADERNO.search(ev))


def _pediram(textos: list[str]) -> set[str]:
    return {"".join(m.groups())[:8] for t in textos for m in CA._CNPJ.finditer(t) if _DESTINO.search(t[max(0, m.start() - 140):m.start()])}


def _marca(razao: str) -> str:
    return next((p for p in C.norm(razao).split() if len(p) > 3 and p not in _COMUNS), "")


def _meses(dia: str) -> int:
    return int(dia[:4]) * 12 + int(dia[4:6])


def _sem_disputa(trecho: str, por_cnpj: dict[str, dict]) -> bool:
    """Vínculo que não atrapalha preço nenhum: itens diferentes; empresas de mesmo nome sem item em comum (LOTHAR Facilities cotou limpeza e
    LOTHAR Segurança, segurança: 300001/002012/2026); orçamentos de serviços pedidos com mais de seis meses de distância (Ebikon, 2025 e 2026:
    150001/007740/2025); sócio que entrou depois da cotação (080007/012862/2023)."""
    if "sem disputa entre si" in trecho or "depois do ano do processo" in trecho:
        return True
    par = [por_cnpj[c] for c in re.findall(r"\b\d{14}\b", trecho) if c in por_cnpj]
    dias = [c["dia"] for c in par if c.get("dia")]
    if "item em comum não demonstrado" in trecho and len(par) == 2:
        if _marca(par[0].get("razao") or "") == _marca(par[1].get("razao") or "") != "":
            return True
        if len(dias) == 2 and _meses(max(dias)) - _meses(min(dias)) > 6:
            return True
    m = _ENTRADAS.search(trecho)
    return bool(m and dias and max(m[1], m[2]) > max(dias))


def _onde(trecho: str, por_cnpj: dict[str, dict]) -> str:
    """Onde o dado comum está. 31/12/2026: em 100005/007407/2025 as propostas trazem e-mails diferentes; o igual é o do cadastro da Receita, e
    quem abria o documento citado não o achava."""
    m = _IDENTICO.search(trecho)
    if not m or m[2] not in por_cnpj or m[3] not in por_cnpj:
        return trecho
    k = _CAMPO[m[1]]
    (pa, ca), (pb, cb) = [((por_cnpj[c].get("contato") or {}).get(k), (por_cnpj[c].get("cadastro") or {}).get(k)) for c in (m[2], m[3])]
    onde = ("no cadastro da Receita" if ca and ca == cb else "nas próprias propostas" if pa and pa == pb else
            "na proposta de uma e no cadastro da Receita da outra" if (pa and pa == cb) or (ca and ca == pb) else "")
    return trecho.replace(m[0], f"{m[0]} ({onde})", 1) if onde else trecho


def avaliar(processo: str, cotacoes: list[dict]) -> dict | None:
    """{grau, vinculos, cnpjs, docs} do P2, só com o que liga cotantes entre si. Contador em comum, sozinho, não conta; empresa baixada
    na data da cotação é outro vício."""
    cotacoes = [c for c in cotacoes if _e_cotacao(c)]
    r = P2CotacoesCombinadas().avaliar({"processo": processo, "cotacoes": [{**c, "fora_de_atividade": None} for c in cotacoes]})
    if r.status != "confirmado":
        return None
    por_cnpj = {c["cnpj"]: c for c in cotacoes}
    trechos = [_onde(_CONTATO.sub("", e["trecho"]), por_cnpj) for e in r.evidencia if e["fonte"] != "contador das cotações" and not _sem_disputa(e["trecho"], por_cnpj)]
    if not trechos:
        return None
    cnpjs = sorted({c for t in trechos for c in re.findall(r"\b\d{14}\b", t)})
    docs = sorted({n for c in cotacoes if c["cnpj"] in cnpjs for n in re.findall(r"\((\d{6,})\)", str(c.get("evidencia") or ""))})
    return {"grau": _NIVEL[r.score], "vinculos": trechos, "cnpjs": cnpjs, "docs": docs, "cotantes": len({c["cnpj"][:8] for c in cotacoes})}


def _datas(texto: str) -> list[tuple[int, int, int]]:
    return [(int(m[1]), CA._MESES[m[2].lower()] if m[2] else int(m[3]), int(m[4])) for m in CA._DATA.finditer(texto)]


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    alvo = [d for d in sel if d.get("tipo") in CA._TIPOS or CA._TITULO.search(str(d.get("titulo") or ""))]
    if not alvo:
        return [], {}
    lidos = [{"ref": d.get("titulo") or "", "tipo": d.get("tipo") or "", "texto": C.ler(pasta, man, d, 200_000)} for d in alvo]
    # patrocínio não disputa preço: as propostas são do próprio evento (Veja, 050001/000716/2026, duas empresas do grupo Abril)
    lidos = [d for d in lidos if "patrocínio" not in d["texto"][:3000].lower() and not _PAINEL.search(d["texto"])]
    try:
        cot = CA.montar_cotacoes(lidos)
    except sqlite3.Error as e:
        print(f"{ID}: {pasta.name} não avaliado: {e}")
        return [], {"cadastro_ilegivel": 1}
    textos = {d["ref"]: d["texto"] for d in lidos}
    quem = _pediram(list(textos.values()))
    contatos = {v for c in cot if c["cnpj"][:8] in quem for f in ("contato", "cadastro") for k in ("telefone", "email") if (v := (c.get(f) or {}).get(k))}
    cot = [c for c in cot if c["cnpj"][:8] not in quem]
    for c in cot:
        c["dia"] = max((f"{a}{m:02d}{d:02d}" for d, m, a in _datas(textos.get(c["evidencia"], ""))), default="")
        c["contato"] = {k: "" if v in contatos else v for k, v in (c.get("contato") or {}).items()}
    r = avaliar(C.processo(pasta.name), cot) if len(cot) >= 2 else None
    return ([{"processo": C.processo(pasta.name), **r}] if r else []), {"processos_com_2_cotantes": int(len(cot) >= 2)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(None, _do_processo, so, limite)
    C.completar_com_ob(brutos)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "valor_pago_ob": b["valor_pago_ob"], "credor": b["credor"], "cnpjs": b["cnpjs"],
        "fato": " ".join(b["cnpjs"] + b["docs"]),
        "prova": f"cotações ou propostas ({', '.join(b['docs'][:4]) or 'documento sem número'}): " + "; ".join(b["vinculos"][:4])
                 + (f"; e mais {len(b['vinculos']) - 4} vínculo(s)" if len(b["vinculos"]) > 4 else "") + f". {b['cotantes']} cotantes lidos",
        "porque": ("cotação serve para mostrar o preço de concorrentes; empresas do mesmo dono ou do mesmo endereço não concorrem entre si. Não "
                   "prova sobrepreço, nem que o órgão ou a contratada soubessem. Inocentes não excluídas: o mesmo grupo cotou itens diferentes; "
                   "o cadastro da Receita é o de hoje, e o vínculo pode ser posterior à cotação; hotéis da mesma rede consultados às claras. "
                   "Requerer os pedidos de cotação, com remetente e data, e as propostas originais"),
        "fonte": "pesquisa de preços nos autos (SEI) × cadastro e sócios da Receita × OB do SIAFE"} for b in brutos]
    return C.resultado(ID, cob.get("processos_com_2_cotantes", 0), cob, achados, "data/sei_arquivo × Receita × SIAFE")
