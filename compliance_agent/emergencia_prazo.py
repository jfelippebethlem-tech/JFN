# -*- coding: utf-8 -*-
"""Emergência que esperou e emergência que não acabou (26/12/2026). Sem IA, só leitura.

A dispensa por emergência (Lei 14.133/2021, art. 75, VIII; Lei 8.666/93, art. 24, IV) supõe urgência e prazo curto. Três sinais:

  esperou   o contrato emergencial saiu 90 dias ou mais depois do ÚLTIMO dia do ano em que o processo foi aberto. É piso: o dia
            da abertura não está no cadastro. Com `termos`, o mesmo serviço, na mesma unidade, foi pago por Termo de Ajuste de
            Contas durante a espera: a urgência existia, o contrato é que não saiu.
  nao_acabou  depois do fim do contrato emergencial a MESMA empresa seguiu no mesmo serviço e unidade por Termo de Ajuste de
            Contas.
  recontratada  duas dispensas emergenciais, em processos diferentes, para a mesma empresa, serviço e unidade, que somadas passam
            de um ano. STF, ADI 6.890: a vedação alcança a recontratação pela mesma emergência além de um ano. `nivel` é `forte`
            com a mesma unidade nomeada nos dois contratos (no cadastro ou no extrato do Diário) ou com o par lido nos autos
            (`config/emergencia_lidos.yaml`); sem unidade nomeada, `a_conferir`: o contrato anterior NÃO é afirmado, só os possíveis.

Cuidados medidos em 26/12/2026:
  · `vig_inicio`/`vig_fim` do SIGA recomeçam a cada aditivo publicado (324/2024 do SAMU: assinado em 16/09/2024 e, no cadastro,
    15/08/2025 a 15/08/2026). Por isso a espera usa a data da contratação e o fim vem de `vigencia.janelas_contratuais`.
  · Processo aberto como LICITAÇÃO e convertido em emergência conta espera que não houve (150001/002990/2025): só os autos dizem.
  · «manutenção» era aprendida dos termos como nome de unidade: 14 dos 24 fortes da 1ª versão não tinham unidade nenhuma.
  · 97% dos termos saem no Diário sem CNPJ: comparar só pelo CNPJ zerava `nao_acabou`. Vale também o nome da empresa.
  · Nos 17 fortes o contrato anterior foi pela Lei 8.666/93: a letra do art. 75, VIII («já contratada com base neste inciso») não
    os alcança. O que se aponta é a mesma emergência passando de um ano, e o texto do achado diz qual lei regia cada um.
  · Objeto que lista várias unidades não prova qual é a do lote: fica fora dos termos e, na recontratada, vai a conferir. O lote 3 do
    080002/010448/2024 é a UPA Jacarepaguá, e o contrato anterior da mesma empresa era da UPA Fonseca.

    python -m compliance_agent.emergencia_prazo
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

from compliance_agent import tac_irregularidades as TI
from compliance_agent import tac_pago as TP
from compliance_agent.fracionamento_emergencia import _RE_ENQ_EMERGENCIA
from compliance_agent.nome_empresa import nome_empresa
from compliance_agent.vigencia import janelas_contratuais

LIDOS = Path(__file__).resolve().parents[1] / "config" / "emergencia_lidos.yaml"
DB = Path(os.environ.get("JFN_DB") or Path(__file__).resolve().parents[1] / "data" / "compliance.db")
ESPERA_MIN = 90
INTERVALO_MIN = 120       # contratos quase simultâneos são lotes ou unidades da mesma compra, não recontratação
# palavras do serviço ou do órgão que os termos põem no lugar da unidade; sozinhas não dizem onde o serviço é prestado
_NAO_E_LUGAR = {"MANUTENCAO", "ONCOLOGIA", "TRANSPLANTES", "REGULACAO", "PSIQUIATRICO", "CRIANCA", "MULHER", "OLHOS", "UPAS", "FSERJ", "SEAP",
                "DIAGNOSTICO", "IMAGEM", "ESPECIALIDADES", "FUNDACAO", "SAUDE", "SEDE", "UNIDADE", "UNIDADES", "POR", "ESTADO", "RIO", "JANEIRO"}
_FORMULA = {"CONTRATACAO", "EMERGENCIAL", "EMPRESA", "ESPECIALIZADA", "ESPECIALIADA", "PRESTACAO", "SERVICO", "SERVICOS", "SEREM", "EXECUTADOS", "PRESTADOS", "PACIENTES",
            "NECESSITEM", "ATENCAO", "ACOMPANHAMENTO", "HOSPITAL", "ESTADUAL", "UNIDADE", "UNIDADES", "FUNDACAO", "SAUDE", "PRESENTE", "TERMO",
            "REFERENCIA", "VISA", "TECNICO", "TECNICOS", "FORNECIMENTO", "EQUIPAMENTO", "EQUIPAMENTOS", "COMODATO", "SISTEMA", "REALIZACAO", "AQUISICAO", "INSUMOS"}
FORA = ("Cancelado", "Em Aprovação", "Aguard. Liberação", "Rejeitado")


def emergenciais(con: sqlite3.Connection) -> list[dict]:
    """Contratos do SIGA cujo processo foi enquadrado como emergência no TCE-RJ, com a janela que tiveram de fato."""
    enq = {s: e for s, e in con.execute("SELECT sei_norm, enquadramento_legal FROM compras_diretas_tcerj") if s and _RE_ENQ_EMERGENCIA.search(e or "")}
    out, vistos = [], set()
    for sei, num, uni, forn, cnpj, obj, dia, valor, st, proc in con.execute(
            "SELECT sei_norm, contratacao, unidade, fornecedor, cnpj, objeto, data_contratacao, valor_contrato, status, processo FROM contratos_siga"):
        if sei in enq and st not in FORA and (sei, num) not in vistos and (d := TI._dia(dia)):
            vistos.add((sei, num))
            out.append({"sei_norm": sei, "contratacao": num, "unidade": uni, "empresa": forn, "cnpj": re.sub(r"\D", "", cnpj or ""),
                        "lei": "8.666/1993" if re.search(r"8\.?666", enq[sei]) else "14.133/2021", "objeto": obj or "", "contratado": d, "valor": float(valor or 0), "processo": proc or sei})
    janelas = janelas_contratuais(con, [c["contratacao"] for c in out]) if out else {}
    for c in out:
        c["fim"] = janelas.get(c["contratacao"], (None, None))[1]
    return out


def _lugares(nomes: list) -> list:
    """Só os nomes com ao menos uma palavra que identifica o lugar."""
    return [rx for rx in nomes if set(re.findall(r"[A-Z]{3,}", rx.pattern.replace("AEO", "").replace("DRA", "").replace("PROF", "").replace("IVX", "")))
            - _NAO_E_LUGAR]


def _unidades(o: str, nomes: list) -> set[str]:
    """As unidades que o texto nomeia, cada uma uma vez: «Mulher Heloneida Studart» não conta de novo como «Heloneida Studart»."""
    achadas, resto = set(), o
    for rx in nomes:                             # do nome mais longo ao mais curto
        resto, k = rx.subn(" ", resto)
        if k:
            achadas.add(rx.pattern)
    return achadas | ({"SAMU"} if "SAMU" in o else set())


def _extrato(con: sqlite3.Connection, c: dict) -> str:
    """O objeto publicado no Diário: é onde está a unidade quando o cadastro repete o objeto do edital."""
    return TI.objeto_do_processo(con, c["empresa"], c["processo"]) + " " + TI.objeto_publicado(con, c["empresa"], c["valor"])


def _preparar(con: sqlite3.Connection, cs: list[dict], ts: list[dict], nomes: list) -> None:
    """Uma vez por contrato e por termo o que a comparação usa: são dezenas de milhares de pares."""
    nomes, grupos = _lugares(nomes), defaultdict(list)
    for c in cs:
        c["chave"] = nome_empresa(c["empresa"])
        grupos[c["cnpj"][:8], c["unidade"]].append(c)
    for c in cs:
        o, c["unidade_no_extrato"] = TP._maiusculas(c["objeto"]), False
        c["palavras"], c["unidades"] = TI._palavras(o), _unidades(o, nomes)
        # o extrato custa uma busca no Diário: só quando há outra emergência parecida da empresa no órgão, fora do intervalo dos lotes
        olha = any(a["sei_norm"] != c["sei_norm"] and abs((a["contratado"] - c["contratado"]).days) >= INTERVALO_MIN
                   and len(TI._palavras(a["objeto"]) & c["palavras"]) >= 2 for a in grupos[c["cnpj"][:8], c["unidade"]])
        if not c["unidades"] and olha and (us := _unidades(pub := TP._maiusculas(_extrato(con, c)), nomes)):
            o, c["unidades"], c["unidade_no_extrato"] = pub, us, True
        c["maiusculo"], c["uma_unidade"] = o, len(c["unidades"]) <= 1
    for t in ts:
        t["rx"], t["samu"] = TI._rx_unidade(TI._lugar(t["objeto"])), "SAMU" in TP._maiusculas(t["objeto"])


def _mesma_empresa(c: dict, t: dict) -> bool:
    return t["cnpj"][:8] == c["cnpj"][:8] if t["cnpj"] and c["cnpj"] else bool(c["chave"]) and t["chave"] == c["chave"]


def _mesmo_servico(c: dict, t: dict) -> bool:
    """Mesma unidade pelo nome inteiro, contrato de uma unidade só, e duas palavras do serviço em comum."""
    if not (c["uma_unidade"] and t["periodo"] and t["servico"]) or len(t["servico"] & c["palavras"]) < min(2, len(t["servico"])):
        return False
    return bool(t["rx"].search(c["maiusculo"])) if t["rx"] else t["samu"] and "SAMU" in c["unidades"]


_RX_ONDE = re.compile(r"\b(?:N[AO]S?|EM|PARA [AO]S?|D[AO]S?) (?:TOD[AO]S AS \w+ DAS )?(?:UNIDADES?|HOSPITAL|HOSPITAIS|UPAS?|CENTRO|INSTITUTO|COMPLEXO|LACEN|LABORATORIO|SEDE)\b")


def _servico(c: dict) -> frozenset[str]:
    """O que se contrata: o objeto até dizer onde, sem a fórmula que todo objeto repete, pelo radical («assistencial» e «assistenciais»)."""
    o = TP._maiusculas(c["objeto"])
    onde = _RX_ONDE.search(o)
    return frozenset(p[:8] for p in TI._palavras(o[:onde.start()] if onde else o) - _FORMULA)


def _parecido(a: dict, b: dict) -> float:
    """Quanto do serviço coincide (0 a 1, sobre o objeto mais curto). Masterlab: dois comodatos no LACEN, de exames diferentes, davam par."""
    pa, pb = _servico(a), _servico(b)
    return len(pa & pb) / min(len(pa), len(pb)) if pa and pb else 0.0


def _recontratadas(cs: list[dict], ts: list[dict], lidos: list[dict]) -> list[dict]:
    """Um registro por contrato novo. O anterior é o mais recente dos que citam a MESMA unidade, ou o que os autos dizem."""
    autos = {x["novo"]: x for x in lidos if x["sinal"] == "recontratada"}
    por: dict[tuple, list[dict]] = {}
    for c in cs:
        if c["cnpj"]:
            por.setdefault((c["cnpj"][:8], c["unidade"]), []).append(c)
    out = []
    for g in por.values():
        for b in g:
            antes = [a for a in g if a["sei_norm"] != b["sei_norm"] and (b["contratado"] - a["contratado"]).days >= INTERVALO_MIN
                     and ((b["fim"] or b["contratado"]) - a["contratado"]).days > 365]
            # no mesmo dia saem vários lotes: vale o de serviço mais parecido
            antes.sort(key=lambda a: (a["contratado"], _parecido(a, b)), reverse=True)
            iguais = [a for a in antes if a["unidades"] and a["unidades"] == b["unidades"] and _parecido(a, b) >= 0.6]
            possiveis = [a for a in antes if not (a["unidades"] and b["unidades"]) and len(k := a["palavras"] & b["palavras"]) >= 3
                         and len(k) >= 0.6 * min(len(a["palavras"]), len(b["palavras"]))]
            if len(b["unidades"]) > 1 and len(b["sei_norm"]) > 16:       # um contrato por lote, todos com o objeto que lista as unidades
                iguais, possiveis = [], iguais + possiveis
            lido = autos.get(b["sei_norm"])
            if lido and lido["resultado"] == "explicado":
                continue
            if lido:
                # `lote`: um processo com vários contratos (a SEEDUC pôs os lotes 2, 3 e 4 no 030029/005720/2023); vale o do mesmo lote
                iguais = [a for a in antes if a["sei_norm"] == lido["anterior"] and a["contratacao"] == lido.get("lote", a["contratacao"])] or iguais
            if not (iguais or possiveis):
                continue
            extra = {"nivel": "forte" if iguais else "a_conferir", "prova": lido["nota"] if lido else ""}
            if iguais:
                a = iguais[0]
                extra |= {"anterior": a["sei_norm"], "anterior_contratado": str(a["contratado"]), "anterior_valor": a["valor"],
                          "anterior_lei": a["lei"], "anterior_objeto": a["objeto"][:200]}
            else:
                extra |= {"anterior": None, "anteriores_possiveis": [a["sei_norm"] for a in possiveis]}
            desde = (iguais or possiveis)[0]["contratado"]
            meio = [t for t in ts if _mesma_empresa(b, t) and _mesmo_servico(b, t) and desde <= TI._janela(t)[0] and TI._janela(t)[1] <= b["contratado"]]
            out.append(_resumo(b, meio, **extra))
    return sorted(out, key=lambda x: (x["nivel"] != "forte", -x["valor"]))


def _resumo(c: dict, ts: list[dict], **extra) -> dict:
    return {**{k: c[k] for k in ("sei_norm", "contratacao", "unidade", "empresa", "cnpj", "valor")}, "objeto": c["objeto"][:200],
            "extrato": c["maiusculo"][:300] if c["unidade_no_extrato"] else "",
            "contratado": str(c["contratado"]), **extra, "valor_termos": round(sum(t["valor"] for t in ts), 2),
            "termos": [{"numero": t["numero"], "processo": t["processo"], "empresa": t["empresa"], "valor": t["valor"],
                        "de": str(TI._janela(t)[0]), "ate": str(TI._janela(t)[1])} for t in ts]}


def _outros_contratos(con: sqlite3.Connection, raizes: set[str], nomes: list) -> dict[str, list[dict]]:
    """Todos os contratos do SIGA dessas empresas, com a janela que tiveram: para saber se o termo caiu sob outro contrato."""
    por, janelas = defaultdict(list), janelas_contratuais(con)
    for num, cnpj, uni, obj in con.execute("SELECT contratacao, cnpj, unidade, objeto FROM contratos_siga"):
        a, b = janelas.get(num, (None, None))
        if a and b and (raiz := re.sub(r"\D", "", cnpj or "")[:8]) in raizes:
            o = TP._maiusculas(obj or "")
            por[raiz].append({"num": num, "unidade": uni, "ini": a, "fim": b, "unidades": _unidades(o, nomes), "palavras": TI._palavras(o)})
    return por


def _cobrem(c: dict, t: dict, outros: dict[str, list[dict]]) -> list[dict]:
    """Outros contratos da empresa no órgão, de objeto parecido, valendo no começo do termo, que citam a mesma unidade ou não dizem qual é."""
    ini = TI._janela(t)[0]
    return [k for k in outros[c["cnpj"][:8]] if k["num"] != c["contratacao"] and k["unidade"] == c["unidade"] and k["ini"] <= ini <= k["fim"]
            and (not k["unidades"] or k["unidades"] & c["unidades"]) and len(k["palavras"] & c["palavras"]) >= 2]


def _nao_acabou(c: dict, depois: list[dict], outros: dict[str, list[dict]]) -> dict | None:
    """Termo sob contrato que cita a mesma unidade sai. Contrato que não diz a unidade não prova nada (4ID no HTO Baixada: o 2024000418
    escondia o caso): o achado fica, `a_conferir`, com o número dele."""
    cob = [(t, _cobrem(c, t, outros)) for t in depois]
    ficam = [(t, ks) for t, ks in cob if not any(k["unidades"] for k in ks)]
    if not ficam:
        return None
    duvida = sorted({k["num"] for _, ks in ficam for k in ks})
    return _resumo(c, [t for t, _ in ficam], fim=str(c["fim"]), nivel="a_conferir" if duvida else "forte", contratos_a_conferir=duvida)


def apurar(con: sqlite3.Connection, lidos: list[dict] | None = None) -> dict:
    lidos = yaml.safe_load(LIDOS.read_text(encoding="utf-8")) if lidos is None else lidos
    cs = emergenciais(con)
    ts = TI.termos(con) if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'doerj_tac'").fetchone() else []
    nomes = TI._nomes(ts)
    _preparar(con, cs, ts, nomes)
    nomes = _lugares(nomes)
    da_empresa = defaultdict(list)               # os termos por nome e por CNPJ: comparar todos com todos levava um minuto
    for t in ts:
        for k in {t["chave"], (t["cnpj"] or "")[:8]} - {"", None}:
            da_empresa[k].append(t)
    esperou, nao_acabou = [], []
    for c in cs:
        ano = int(c["sei_norm"][-4:]) if c["sei_norm"][-4:].isdigit() else 0
        espera = (c["contratado"] - date(ano, 12, 31)).days if 2015 <= ano <= c["contratado"].year else -1
        if espera >= ESPERA_MIN:
            antes = [t for t in ts if _mesmo_servico(c, t) and TI._janela(t)[0] >= date(ano, 1, 1) and TI._janela(t)[1] <= c["contratado"]]
            esperou.append(_resumo(c, antes, espera_minima_dias=espera))
        # os termos que começam depois do fim: o termo começa depois dele
        depois = [t for t in {id(t): t for k in (c["chave"], c["cnpj"][:8]) for t in da_empresa.get(k, ())}.values()
                  if c["fim"] and _mesma_empresa(c, t) and _mesmo_servico(c, t) and TI._janela(t)[0] >= c["fim"]]
        if depois:
            nao_acabou.append((c, depois))
    outros = _outros_contratos(con, {c["cnpj"][:8] for c, _ in nao_acabou if c["cnpj"]}, nomes)
    nao_acabou = [x for c, d in nao_acabou if (x := _nao_acabou(c, d, outros))]
    esperou.sort(key=lambda x: (-bool(x["termos"]), -x["espera_minima_dias"]))
    nao_acabou.sort(key=lambda x: (x["nivel"] != "forte", -x["valor_termos"]))
    return {"emergenciais": len(cs), "esperou": esperou, "nao_acabou": nao_acabou,
            "recontratada": _recontratadas(cs, ts, lidos)}


if __name__ == "__main__":
    print(json.dumps(apurar(sqlite3.connect(f"file:{DB}?mode=ro", uri=True)), ensure_ascii=False, indent=1))
