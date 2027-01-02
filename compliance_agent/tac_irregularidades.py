# -*- coding: utf-8 -*-
"""Irregularidades TERMO A TERMO nos Termos de Ajuste de Contas do Diário Oficial (25/12/2026). Sem IA, só leitura.

Dono: «se debruçar bem em destrinchar os tacs e verificar diversas irregularidades». Os outros módulos olham a EMPRESA
(`tools/doerj_tac_favorecimento`), a sequência de meses (`tac_pago.cadeias`), quem trabalha (`pessoas_tac`) e a apuração
(`tac_apuracao`). Aqui cada termo é confrontado com os outros termos, com a Ordem Bancária paga, com os contratos e com a Receita:

  pago_em_dobro        mesma empresa, serviço, unidade e mês, em processos diferentes, com o MESMO valor e os dois pagos
  dois_termos_no_mes   idem, com valores diferentes: pode ser serviço dividido (equipes, setores) ou parte repetida
  meses_sem_termo      o processo pagou à empresa mais do que os termos publicados somam, em mais meses do que eles citam
  pago_sem_assinatura  a ordem bancária saiu antes da data de assinatura do termo
  contrato_vigente     havia contrato da mesma empresa e serviço, citando a MESMA unidade, valendo em todo o período indenizado
  contrato_paralelo    idem, sem o contrato dizer a unidade: por contrato, quanto a empresa recebeu por fora dele
  empresa_nova         a empresa tinha menos de um ano quando começou o serviço indenizado
  sancionada           sanção que alcança o Estado do RJ já valia durante o serviço indenizado
  sancionada_depois    valia na assinatura do termo, mas começou depois do serviço (ou o termo não diz o período)
  divida_antiga        o termo reconhece serviço terminado há mais de cinco anos (Decreto 20.910/1932: prescrição em cinco anos)
  valor_saltou         o valor mensal do mesmo serviço na mesma unidade mudou de patamar para cima, estável antes e depois
  cresceu_sem_contrato o mesmo serviço na mesma unidade passou de 125% do valor inicial em até doze meses: num contrato, seria o limite do aditivo
  consumo_no_teto      refeição, roupa lavada ou exame cobrado quase pelo mesmo valor em meses de tamanhos diferentes: a conta segue um teto, não o consumo
  acima_do_contrato    o termo custa ao menos 20% mais que o contrato do mesmo serviço, na mesma unidade, começado ou acabado em até 200 dias
  pago_com_atraso      mais de um ano entre o fim do serviço e o primeiro pagamento

Cuidados aprendidos no ensaio: ordens iguais no mesmo dia costumam ser MESES diferentes (olhar a competência); ordem devolvida
pelo banco e refeita não é pagamento repetido (`ob_paga_sql` já a exclui); o processo pode pagar também a outra empresa (só conta
o credor do termo). Indício não é acusação: `nivel` diz o que falta conferir nos autos.

    python -m compliance_agent.tac_irregularidades [--saida data/tac_irregularidades.json]
"""
from __future__ import annotations

import argparse
import calendar
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from compliance_agent import tac_pago as TP
from compliance_agent.dominio import processo_id as PID
from compliance_agent.dominio.pagamento import ob_paga_sql
from compliance_agent.limites_aditivo import teto_acrescimo
from compliance_agent.nome_empresa import nome_empresa
from compliance_agent.rescisoes_doerj import objeto_do_processo, objeto_publicado
from compliance_agent.vigencia import janelas_contratuais

RAIZ = Path(__file__).resolve().parents[1]
NIVEL = {"pago_em_dobro": "forte", "sancionada": "forte", "pago_sem_assinatura": "medio", "contrato_vigente": "medio",
         "divida_antiga": "medio", "valor_saltou": "medio", "cresceu_sem_contrato": "medio", "consumo_no_teto": "medio", "acima_do_contrato": "medio",
         "meses_sem_termo": "medio", "contrato_paralelo": "a_conferir", "dois_termos_no_mes": "a_conferir", "empresa_nova": "a_conferir", "pago_com_atraso": "a_conferir", "sancionada_depois": "a_conferir",
         "contrato_de_outra": "a_conferir"}
ROTULO = {"pago_em_dobro": "Pago duas vezes", "sancionada": "Empresa punida durante o serviço", "sancionada_depois": "Empresa punida só na assinatura", "pago_sem_assinatura": "Pago antes de assinar",
          "contrato_vigente": "Tinha contrato na mesma unidade", "divida_antiga": "Dívida com mais de 5 anos", "meses_sem_termo": "Meses pagos sem termo publicado",
          "contrato_paralelo": "Contrato em vigor, unidade a conferir", "dois_termos_no_mes": "Dois termos no mesmo mês",
          "empresa_nova": "Empresa com menos de um ano", "valor_saltou": "Mensalidade subiu de patamar", "cresceu_sem_contrato": "Cresceu além do limite de aditivo",
          "consumo_no_teto": "Consumo sempre no mesmo valor", "acima_do_contrato": "Mais caro que o contrato da unidade",
          "pago_com_atraso": "Pago mais de um ano depois",
          "contrato_de_outra": "Outra empresa tinha o contrato"}
FORCA = {"forte": "Forte", "medio": "Médio", "a_conferir": "A conferir"}
FOLGA = 1.02                 # o pago pode passar do publicado por arredondamento e reajuste mínimo
SALTO, ESTAVEL = 1.12, 1.03  # acima do reajuste anual comum; três meses antes e três depois quase iguais (serviço por produção varia todo mês)
DIAS_NOVA, DIAS_ATRASO, ANOS_PRESCRICAO = 365, 365, 5
PISO_DOBRO = 5000.0          # abaixo disso o valor igual costuma ser preço de tabela por paciente (caixa cirúrgica)
LIMITE_ADITIVO = 1 + teto_acrescimo(None)        # Lei 14.133/2021, art. 125
_RX_DATA = re.compile(r"(?<![\d/])(?:(\d{1,2})/)?(\d{1,2})/((?:20)\d{2})(?!\d)")
_RX_SERVICO = re.compile(r"PRESTACAO DE(?: SERVICOS?)?(?: DE| DO| DA)? (.{4,90}?)(?:,| PARA | NO PERIODO| REFERENTE| NO HOSPITAL|$)")
_VAZIAS = {"PARA", "COMO", "PELA", "PELO", "SERVICO", "SERVICOS", "PRESTACAO", "FORNECIMENTO", "CONTRATACAO", "EMPRESA", "ESPECIALIZADA",
           "HOSPITAL", "ESTADUAL", "UNIDADE", "UNIDADES", "ESTADO", "JANEIRO", "SAUDE", "FUNDACAO", "INCLUINDO", "ATENDER", "NECESSIDADES"}


def _dia(s) -> date | None:
    s = str(s or "").strip()[:10]
    for f in ("%d/%m/%Y", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def _palavras(t: str | None) -> frozenset[str]:
    return frozenset(p for p in re.findall(r"[A-Z]{4,}", TP._maiusculas(t or "")) if p not in _VAZIAS)


# 01/01/2027, Eco Rio no Hospital da Mulher: «apoio assistencial» até 04/2026 e «apoio técnico assistencial» desde 05/2026 eram duas séries, e a
# mensalidade que subiu de R$ 4,39 mi para R$ 5,23 mi não aparecia. Estas palavras não mudam QUAL é o serviço dentro da mesma unidade.
_ENFEITE = {"TECNICO", "TECNICOS", "TECNICA", "ESPECIALIZADO", "ESPECIALIZADOS", "PREPARO", "REFERENTE", "REFERENTES", "COMPLETAS", "CONTINUO", "CONTINUOS"}
_SINONIMO = {"REFEICOES": "ALIMENTACAO", "REFEICAO": "ALIMENTACAO", "ALIMENTOS": "ALIMENTACAO", "ALIMENTACOES": "ALIMENTACAO", "ASSISTENCIAIS": "ASSISTENCIAL",
             "OPERACIONAIS": "OPERACIONAL", "ADMINISTRATIVOS": "ADMINISTRATIVO", "LABORATORIAL": "LABORATORIAIS"}


def _serie(servico: frozenset[str]) -> frozenset[str]:
    """O serviço sem as palavras que variam de um extrato para outro: é por ele que os meses da mesma unidade se juntam."""
    return frozenset(_SINONIMO.get(p, p) for p in servico - _ENFEITE) or servico


def _mes_de(competencia) -> int | None:
    m = re.fullmatch(r"(\d{2})/(\d{4})", str(competencia or "").strip())
    return int(m[2]) * 12 + int(m[1]) - 1 if m else None


def termos(con: sqlite3.Connection) -> list[dict]:
    """Um dict por termo publicado; republicação do mesmo termo (processo, número e valor) conta uma vez, na 1ª data."""
    vistos, out = set(), []
    for doe, num, org, forn, cnpj, valor, proc, obj, ass in con.execute(
            "SELECT data_doe, numero_tac, orgao, fornecedor, cnpj, valor, processo, objeto, data_assinatura FROM doerj_tac "
            "WHERE fornecedor IS NOT NULL AND valor > 0 ORDER BY data_doe"):
        k = PID.chave_processo(proc or "")
        t = TP._maiusculas(obj or "")
        per, uni, serv = TP._periodo(t), TP._RX_UNIDADE.search(t), _RX_SERVICO.search(t)
        # sem número, só é republicação se o período também for o mesmo
        ch = (k, num or per or (obj or "")[:120], round(valor, 2))
        # 25/12/2026: o mesmo termo também volta ao Diário com OUTRO número (Medsur, 030223/2024: 026/2025 e 567/2025)
        de_novo = (k, per, round(valor, 2), re.sub(r"\W", "", TP._maiusculas(forn))[:3]) if per else ch       # «MED-SUR» e «MEDSUR»
        if not k or ch in vistos or de_novo in vistos:
            continue
        vistos |= {ch, de_novo}
        nome, sigla = TP._unidade(uni.group(1).strip(" ,.-")) if uni else (None, None)
        out.append({"processo": k, "numero": num, "doe": doe, "assinado": _dia(ass), "orgao": org, "empresa": forn, "chave": nome_empresa(forn),
                    "cnpj": cnpj, "valor": round(valor, 2), "periodo": per, "unidade": sigla or nome,
                    "servico": _palavras(serv.group(1)) if serv else frozenset(), "objeto": obj})
    return out


def pagamentos(con: sqlite3.Connection, processos: set[str]) -> dict[str, list[dict]]:
    """{processo: ordens bancárias PAGAS}, com credor e competência."""
    from compliance_agent.processo_da_ob import coluna
    out: dict[str, list[dict]] = defaultdict(list)
    for proc, ob, em, v, cred, nome, comp, ug in con.execute(
            f"SELECT {coluna(con)}, numero_ob, data_emissao, valor, credor, nome_credor, competencia, ug_emitente FROM ob_orcamentaria_siafe "
            f"WHERE coalesce(processo,'') <> '' AND {ob_paga_sql(con)}"):
        k = PID.chave_processo(proc)
        if k in processos:
            dia, mes = _dia(em), _mes_de(comp)
            while dia and mes is not None and mes > dia.year * 12 + dia.month - 1:      # indenização é de serviço já prestado: competência
                mes -= 12                                                                # 11/2025 em ordem de 01/04/2025 é ano digitado errado
            out[k].append({"ob": ob, "ug": ug, "dia": dia, "valor": float(v or 0), "cnpj": re.sub(r"\D", "", str(cred or "")),
                           "chave": nome_empresa(nome or ""), "mes": mes})
    return out


def _do_credor(t: dict, obs: list[dict]) -> list[dict]:
    """As ordens pagas à empresa do termo, pelo CNPJ (raiz) ou pelo nome; outra empresa no mesmo processo fica fora."""
    raiz = (t["cnpj"] or "")[:8]
    return [o for o in obs if (raiz and o["cnpj"][:8] == raiz) or o["chave"] == t["chave"]]


def _achado(regra: str, ts: list[dict], valor: float, texto: str, conferir: str, obs: list[dict] = ()) -> dict:
    return {"regra": regra, "nivel": NIVEL[regra], "empresa": ts[0]["empresa"], "cnpj": next((t["cnpj"] for t in ts if t["cnpj"]), None),
            "orgao": ts[0]["orgao"], "valor": round(valor, 2), "texto": texto, "conferir": conferir,
            "termos": [{"processo": t["processo"], "numero": t["numero"], "doe": t["doe"], "valor": t["valor"]} for t in ts],
            "obs": [{"ob": o["ob"], "ug": o["ug"], "dia": str(o["dia"] or ""), "valor": round(o["valor"], 2)} for o in obs]}


_RX_DIAS = re.compile(r"(\d{2}\s?/\s?\d{2}\s?/\s?\d{4})\s*(?:a|à|á|at[eé]|e|-|–)\s*(\d{2}\s?/\s?\d{2}\s?/\s?\d{4})(?!\d)", re.I)


def _dias(objeto: str | None) -> tuple[date, date] | None:
    """Primeiro e último dia do serviço; None quando o objeto não diz, diz mais de um período ou diz um ao contrário."""
    achados = {(_dia(a.replace(" ", "")), _dia(b.replace(" ", ""))) for a, b in _RX_DIAS.findall(objeto or "")}
    if len(achados) != 1:
        return None
    ini, fim = achados.pop()
    return (ini, fim) if ini and fim and ini <= fim else None


def _janela(t: dict) -> tuple[date, date]:
    """Do primeiro ao último dia do serviço. Sem os dias no objeto, os meses inteiros. 25/12/2026, UPA Irajá: termo de 30 e 31/01 lido
    como janeiro inteiro acusava o contrato que tinha acabado em 29/01."""
    if (d := _dias(t["objeto"])) and all(x.year * 12 + x.month - 1 == m for x, m in zip(d, t["periodo"])):
        return d
    ini, fim = (date(m // 12, m % 12 + 1, dia) for m, dia in zip(t["periodo"], (1, 28)))
    return ini, fim


def _se_cruzam(g: list[dict], obs: dict[str, list[dict]]) -> list[dict]:
    """Os termos com dia em comum com termo de outro processo. Dias 1 a 5 e 6 a 30 são serviços seguidos, não repetidos
    (25/12/2026, 4ID no Hemorio). Sem os dias no objeto, o termo continua no grupo.
    Ordens pagas de competências sem mês em comum também são serviços diferentes: o extrato repetiu o período (Air Liquide, 05 e 07/2024)."""
    dias = [_dias(t["objeto"]) for t in g]
    meses = [{o["mes"] for o in obs.get(t["processo"], ()) if o["mes"]} for t in g]
    return [t for t, d, m in zip(g, dias, meses) if any(
        o["processo"] != t["processo"] and (not d or not e or (d[0] <= e[1] and e[0] <= d[1])) and (not m or not n or m & n)
        for o, e, n in zip(g, dias, meses))]


def repetidos(ts: list[dict], pagos: dict[str, list[dict]]) -> list[dict]:
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for t in ts:
        if t["periodo"] and t["unidade"] and t["servico"]:
            grupos[t["chave"], t["unidade"], _serie(t["servico"]), t["periodo"]].append(t)
    out = []
    for (_, uni, _, per), g in grupos.items():
        if len({t["processo"] for t in g}) < 2:
            continue
        mes, ob = TP._mes(per[0]), {t["processo"]: _do_credor(t, pagos.get(t["processo"], [])) for t in g}
        for v in sorted({t["valor"] for t in g}):
            iguais = _se_cruzam(list({t["processo"]: t for t in g if t["valor"] == v}.values()), ob)
            iguais = [t for t in iguais if ob[t["processo"]]]
            if len(iguais) > 1 and v >= PISO_DOBRO:
                out.append(_achado("pago_em_dobro", iguais, v * (len(iguais) - 1),
                                   f"O mesmo serviço em {uni}, de {mes}, foi pago em {len(iguais)} processos, com o mesmo valor em cada um.",
                                   "Comparar as notas fiscais e os atestos dos processos: nota igual prova a repetição; notas diferentes podem ser lotes distintos.",
                                   [o for t in iguais for o in ob[t["processo"]]]))
        g = _se_cruzam(g, ob)
        if len({t["valor"] for t in g}) > 1:
            out.append(_achado("dois_termos_no_mes", g, sum(t["valor"] for t in g) - max(t["valor"] for t in g),
                               f"{len(g)} termos para o mesmo serviço em {uni}, de {mes}, com valores diferentes.",
                               "Ver se cada termo cobre equipe ou setor diferente; repetição de posto ou plantão entre eles é pagamento em dobro."))
    return out


def do_processo(ts: list[dict], pagos: dict[str, list[dict]]) -> list[dict]:
    por: dict[tuple, list[dict]] = defaultdict(list)
    da_mesma: dict[str, list[dict]] = defaultdict(list)
    for t in ts:
        por[t["processo"], t["chave"]].append(t)
        da_mesma[t["chave"]].append(t)
    out = []
    for (k, _), g in por.items():
        obs = sorted(_do_credor(g[0], pagos.get(k, [])), key=lambda o: o["dia"] or date.max)
        if not obs:
            continue
        pub, pago = sum(t["valor"] for t in g), sum(o["valor"] for o in obs)
        meses = {o["mes"] for o in obs if o["mes"]}
        citados = {m for t in g if t["periodo"] for m in range(t["periodo"][0], t["periodo"][1] + 1)}
        if pago > pub * FOLGA + 1 and citados and meses - citados:
            # a ordem pode citar o processo do mês vizinho (Betel: o termo de dez/2024 está no 2479, a OB cita o 2020): há termo, só trocou o número
            fora = [o for o in obs if o["mes"] and o["mes"] not in citados and not any(
                t["processo"] != k and (o["mes"] in _meses_citados(t["objeto"]) or t["periodo"] and t["periodo"][0] <= o["mes"] <= t["periodo"][1]) and TP.MINIMO <= o["valor"] / t["valor"] <= FOLGA
                for t in da_mesma[g[0]["chave"]])]
            if fora:
                out.append(_achado("meses_sem_termo", g, sum(o["valor"] for o in fora),
                                   f"Pago {_moeda(pago)} e publicado {_moeda(pub)}; meses pagos sem termo localizado: {', '.join(TP._mes(m) for m in sorted({o['mes'] for o in fora}))}.",
                                   "Procurar no processo o termo desses meses: a publicação pode reunir vários ou não ter sido lida.", fora))
        if len(g) == 1:                      # com vários termos não se sabe qual ordem é de qual
            t, prim = g[0], obs[0]["dia"]
            casa = TP.MINIMO <= pago / pub <= FOLGA
            if casa and t["assinado"] and prim and prim < t["assinado"] and (t["assinado"] - prim).days < 730:
                out.append(_achado("pago_sem_assinatura", g, pago, f"Pago em {prim:%d/%m/%Y}; o termo só foi assinado em {t['assinado']:%d/%m/%Y}.",
                                   "Conferir no SEI a data da assinatura eletrônica: o Diário pode trazer a data errada.", obs))
            if casa and t["periodo"] and prim:
                fim = t["periodo"][1]
                dias = (prim - date(fim // 12, fim % 12 + 1, 28)).days
                # mesmo mês, um ano depois na OB: o extrato errou o ano (Judkal: «janeiro de 2025», OB com competência 01/2026)
                if dias > DIAS_ATRASO and meses != {fim + 12}:
                    out.append(_achado("pago_com_atraso", g, pago, f"Serviço até {TP._mes(fim)}, pago só em {prim:%d/%m/%Y} ({dias} dias).",
                                       "Ver quem segurou o processo e se houve juros ou reconhecimento de dívida de ano anterior.", obs))
    return out


_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
_RX_MES_EXTENSO = re.compile(rf"\b({'|'.join(_MESES)}|marco)(?:\s+de|/)?\s*(20\d{{2}})\b", re.I)
_RX_ATO = re.compile(r"(?:\bn\s?[.º°o]*|\b(?:contrato|decreto|lei|processo|termo|edital|preg[ãa]o|ata|resolu[çc][ãa]o|portaria|aditivo|conv[êe]nio|tac)s?\b[^\d]{0,12})\s*"
                     r"(?:\d{1,4}/\d{2,4}\s*(?:\([^)]*\))?\s*(?:,|;|\be\b)\s*)*$", re.I)      # e a lista: «nº 09/2018 (lote 02), 10/2018 (lote 03)»


def _meses_citados(objeto: str | None) -> list[int]:
    """Os meses que o objeto cita como DATA. «Contrato SEEDUC nº 10/2018» e «Decreto nº 12/2011» são números de ato: lidos como data,
    faziam de 7 termos de 2021 a 2023 uma dívida de mais de 5 anos (25/12/2026)."""
    o = objeto or ""
    out = [int(m[3]) * 12 + int(m[2]) - 1 for m in _RX_DATA.finditer(o)
           if 1 <= int(m[2]) <= 12 and (m[1] or not _RX_ATO.search(o[max(0, m.start() - 120):m.start()]))]
    return out + [int(m[2]) * 12 + _MESES.index(m[1].lower().replace("marco", "março")) for m in _RX_MES_EXTENSO.finditer(o)]


def _ate(txt: str | None, n: int) -> str:
    """Até `n` letras, sem cortar palavra nem número de processo; «…» diz que havia mais."""
    txt = re.sub(r"\s+", " ", txt or "").strip()
    return txt.rstrip(" ,;.") if len(txt) <= n else (txt[:n + 1].rpartition(" ")[0] or txt[:n]).rstrip(" ,;.") + "…"


def divida_antiga(ts: list[dict]) -> list[dict]:
    """Serviço cujo mês mais recente citado no objeto terminou mais de cinco anos antes da assinatura (ou da publicação)."""
    out = []
    for t in ts:
        ref = t["assinado"] or _dia(t["doe"])
        meses = _meses_citados(t["objeto"])
        fim = t["periodo"][1] if t["periodo"] else max(meses, default=None)
        if TP._RX_DATA_DO_MATERIAL.search(TP._maiusculas(t["objeto"] or "")):
            continue
        if ref and fim and ref.year * 12 + ref.month - 1 - fim > ANOS_PRESCRICAO * 12:
            out.append(_achado("divida_antiga", [t], t["valor"], f"Termo de {ref:%d/%m/%Y} reconhece serviço cuja última data citada é {TP._mes(fim)}, há mais de {ANOS_PRESCRICAO} anos.",
                               "Ver no processo o que interrompeu a prescrição (pedido da empresa, reconhecimento anterior, ação) e o parecer jurídico."))
    return out


def _series(ts: list[dict]) -> dict[tuple, dict[int, list[dict]]]:
    """{(empresa, unidade, serviço): {mês: termos do mês inteiro}}."""
    out: dict[tuple, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for t in ts:
        if t["periodo"] and t["periodo"][0] == t["periodo"][1] and t["unidade"] and t["servico"]:
            d = _dias(t["objeto"])
            if not d or (d[1] - d[0]).days >= 26:
                out[t["chave"], t["unidade"], _serie(t["servico"])][t["periodo"][0]].append(t)
    return out


def valor_saltou(ts: list[dict]) -> list[dict]:
    """01/01/2027, radiologia do HEAL: R$ 223.200,64 por mês em 2023 e R$ 362.444,59 em todos os meses desde 06/2024. Só termo de um
    mês inteiro e mês com um termo só. O valor é a diferença somada nos meses pagos no patamar novo."""
    out = []
    for (_, uni, _), meses in _series(ts).items():
        s = [(m, g[0]) for m, g in sorted(meses.items()) if len(g) == 1]
        for i in range(3, len(s) - 2):
            antes, depois = ([t["valor"] for _, t in s[a:i + b]] for a, b in ((i - 3, 0), (i, 3)))
            velho, novo = sorted(antes)[1], sorted(depois)[1]
            if max(antes) > min(antes) * ESTAVEL or max(depois) > min(depois) * ESTAVEL or novo < velho * SALTO or s[i + 2][0] - s[i - 3][0] > 12:
                continue
            if any(len(g) > 1 for m, g in meses.items() if s[i - 3][0] <= m <= s[i + 2][0]):      # equipes em termos separados: não se sabe qual é qual
                continue
            no_novo = [t for _, t in s[i:] if t["valor"] >= novo / ESTAVEL]
            out.append(_achado("valor_saltou", [s[i - 1][1], *no_novo], sum(t["valor"] - velho for t in no_novo),
                               f"O mesmo serviço em {uni} custava {_moeda(velho)} por mês até {TP._mes(s[i - 1][0])} e passou a {_moeda(novo)} em "
                               f"{TP._mes(s[i][0])}: aumento de {(novo / velho - 1) * 100:.0f}%, em {len(no_novo)} termo(s).",
                               "Comparar a quantidade de postos e equipamentos dos dois períodos: sem aumento do serviço, pedir a pesquisa de preços que sustentou o valor novo."))
            break
    return out


# posto fixo de trabalho: a quantidade é decidida pelo órgão. No resto (manutenção, exame, material) o valor acompanha a demanda
_RX_POSTO = re.compile(r"ASSISTENCIAL|OPERACIONAL|ADMINISTRATIV|LIMPEZA|VIGILANCIA|PORTARIA|RECEPCAO|MEDIC[AO]S?\b")


def cresceu_sem_contrato(ts: list[dict]) -> list[dict]:
    """01/01/2027, Eco Rio no HEER: R$ 993.717,16 em 07/2025 e R$ 1.730.330,15 em 09/2026, mês a mês, por termo. Num contrato, o acréscimo
    para em 25% (art. 125 da Lei 14.133/2021). Compara três meses da série com três de até doze meses antes, e os três têm de passar do limite
    contado do MAIOR mês já pago até ali: voltar ao patamar antigo não é crescer (HECC, R$ 1,59 mi em 06/2024 e R$ 1,91 mi em 06/2026). Mês com mais de um termo vale pelo maior: termo de outra equipe não é crescimento. O valor é só o que passa dos 25%, do patamar novo em diante.
    Medido na VM-1 sobre `doerj_tac` (14.569 termos): 22 casos. Lido: Bravo no IECAC, 07/2026 (080002/024004/2026), R$ 2.523.247,63 contra
    R$ 1,28 mi um ano antes, e a CI de cobrança (139793570) diz que o serviço teve «igual teor ao do contrato anteriormente vigente». Falta a medida no acervo inteiro."""
    ja = {t["processo"] for a in valor_saltou(ts) for t in a["termos"]}
    out = []
    for (_, uni, serv), meses in _series(ts).items():
        s = [(m, max(g, key=lambda t: t["valor"])) for m, g in sorted(meses.items())]
        melhor = None
        for i in range(len(s) - 5):
            antes = max(t["valor"] for _, t in s[:i + 3])
            for j in range(i + 3, len(s) - 2):
                if s[j + 2][0] - s[i][0] > 12:
                    break
                fim = [t["valor"] for _, t in s[j:j + 3]]
                r = sorted(fim)[1] / antes
                if min(fim) > antes * LIMITE_ADITIVO and (not melhor or r > melhor[0]):
                    melhor = r, i, j
        if not melhor or ja & {t["processo"] for _, t in s[melhor[2]:melhor[2] + 3]}:
            continue
        r, i, j = melhor
        velho = max(t["valor"] for _, t in s[:i + 3])
        novo = sorted(t["valor"] for _, t in s[j:j + 3])[1]
        altos = [t for _, t in s[j:] if t["valor"] > velho * LIMITE_ADITIVO]
        a = _achado("cresceu_sem_contrato", [s[i][1], *altos], sum(t["valor"] - velho * LIMITE_ADITIVO for t in altos),
                    f"O mesmo serviço em {uni} custava no máximo {_moeda(velho)} por mês até {TP._mes(s[i + 2][0])} e chegou a "
                    f"{_moeda(novo)} entre {TP._mes(s[j][0])} e {TP._mes(s[j + 2][0])}: {(r - 1) * 100:.0f}% a mais, sem contrato. "
                    "Em contrato, o acréscimo não passa de 25% (art. 125 da Lei 14.133/2021).",
                    "Ver quem autorizou o aumento e com que justificativa: novo setor ou leito aberto explica a quantidade, mas não a falta de contrato.")
        out.append(a if _RX_POSTO.search(" ".join(serv)) else a | {"nivel": "a_conferir"})
    return out


_RX_CONSUMO = re.compile(r"ALIMENTAC|REFEIC|DIETA|LAVANDERIA|ROUPA|RESIDUO|GASES|EXAME|LABORATORIA|HEMODIALISE|ESTERILIZ")


def consumo_no_teto(ts: list[dict]) -> list[dict]:
    """01/01/2027, Nova Rodovia no HEAL: R$ 1.111.663,00 em 11/2025, R$ 1.111.663,75 em 02/2026 e R$ 1.111.662,59 em 03/2026, meses de 30, 28 e 31 dias,
    em serviço pago por refeição servida. Três ou mais meses a menos de 0,05% um do outro, com valores diferentes entre si, são conta feita para caber
    num limite. Valor idêntico todo mês é preço mensal e não entra. Os meses encostados têm de ser ao menos um quarto da série.
    Lido (080002/010765/2026): a planilha que dá o preço ao termo traz a coluna «estimativa de consumo mensal», e não o que foi servido.
    Medido na VM-1 sobre `doerj_tac` (646 séries de consumo): 2 acesas, e 33 a menos de 0,2% ficaram fora, 27 delas de preço mensal fixo. Falta o acervo."""
    out = []
    for (_, uni, serv), meses in _series(ts).items():
        if not _RX_CONSUMO.search(" ".join(serv)):
            continue
        s = sorted(((t["valor"], m, t) for m, g in meses.items() for t in [max(g, key=lambda t: t["valor"])]), key=lambda x: x[:2])
        faixa = max(([x for x in s if v <= x[0] <= v * 1.0005] for v, _, _ in s), key=len)
        if (len(faixa) < max(3, len(s) / 4) or len({v for v, _, _ in faixa}) < 3
                or len({calendar.monthrange(m // 12, m % 12 + 1)[1] for _, m, _ in faixa}) < 2):
            continue
        faixa.sort(key=lambda x: x[1])
        out.append(_achado("consumo_no_teto", [t for _, _, t in faixa], sum(v for v, _, _ in faixa),
                           f"Serviço cobrado por consumo em {uni} custou quase o mesmo em {len(faixa)} meses de tamanhos diferentes: "
                           + ", ".join(f"{_moeda(v)} em {TP._mes(m)}" for v, m, _ in faixa[:6]) + ". O valor parece seguir um limite, não o que foi servido.",
                           "Conferir a medição diária contra o censo de pacientes e o valor mensal do último contrato: cobrar só até o limite explica o valor, mas a quantidade medida tem de mostrar o excedente."))
    return out


def _moeda(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


_FORA_DO_NOME = {"UPA", "HOSPITAL", "INSTITUTO", "ESTADUAL", "REGIONAL", "CENTRO", "DOUTOR", "DOUTORA", "RIO", "FUNDACAO", "SAUDE", "ESTADO",
                 "JANEIRO", "SECRETARIA", "UNIDADE", "UNIDADES", "COMO", "PARA", "UTILIZACAO", "SEDE"}


def _rx_unidade(lugar: str) -> re.Pattern | None:
    """O nome da unidade INTEIRO e na ordem. Palavra solta não serve: o Hospital Ricardo Cruz casava com um contrato que cita
    «Ricardo de Albuquerque» e «Santa Cruz». O numeral conta: UPA Campo Grande I não é a Campo Grande II."""
    nome = [p for p in re.findall(r"\b(?:[A-Z]{3,}|[IVX]{1,4})\b", lugar) if p not in _FORA_DO_NOME and p not in {"DOS", "DAS"}]
    if not any(len(p) > 3 for p in nome):
        return None
    # termo que diz só «UPA Nova Iguaçu» não prova que é a Nova Iguaçu II do contrato
    sem_numero = "" if re.fullmatch(r"[IVX]{1,4}", nome[-1]) else r"(?!\W+[IVX]{1,4}\b)"
    return re.compile(r"\b" + r"\W+(?:(?:D[AEO]S?|E|DRA?|PROF)\W+)*".join(nome) + r"\b" + sem_numero)


def _lugar(objeto: str | None) -> str:
    m = TP._RX_UNIDADE.search(TP._maiusculas(objeto or ""))
    return re.split(r" - |\(|,", m.group(1))[0] if m else ""          # sem a sigla («- HEGV»), que o contrato não escreve


_RX_SIGLA_UNIDADE = re.compile(r"(?:- ?|\()([A-Z]{4,8})\b(?=\)|,|;| E |$)")
_RX_TIPO_UNIDADE = re.compile(r"\b(?:UPAS?|HOSPITAL|HOSPITAIS|INSTITUTO (?:ESTADUAL|DE)|CENTRO (?:ESTADUAL|PSIQ\w*|DE DIAG\w*|DE RASTREIO)|COMPLEXO REGIONAL|LABORATORIO CENTRAL|HEMORIO|"
                              r"LACEN|SAMU|SEDE|PRONTO.SOCORRO|CENTRAL (?:ESTADUAL )?DE (?:REGULACAO|TRANSPLANTES)|AMBULANCIAS?|"
                              r"AMBULATORIO MEDICO|CENTRO DE ESPECIALIDADES|AME|CRLS|NAT|TIH|TRANSPORTE INT(?:RA|ER).HOSPITALAR|RIOFARMES|"
                              r"CAMARA DE RESOLUCAO|NUCLEO DE|FARMACIA ESTADUAL|SERVICO ESPECIALIZADO EM ENGENHARIA|SANATORIO|POSTO DE ATENDIMENTO|POLO)\b")
# «na unidade X, sob gestão da Fundação» é uma só, e «para atender a demanda das unidades» é a finalidade: nenhuma das duas é «todas»
_RX_TODAS = re.compile(r"\bUNIDADES\b[^.]{0,60}(?:\bGERID[AO]S PEL|\bSOB (?:A )?GESTAO)|(?<!DEMANDA )(?<!DEMANDAS )\b(?:TODAS AS|DEMAIS|DIVERSAS|NAS|DAS) UNIDADES\b|\bUNIDADES (?:DE SAUDE|ASSISTENCIAIS|HOSPITALARES|SOB)\b")


def _trecho_do_lugar(objeto: str | None) -> str:
    """Tudo o que o termo escreve entre «para o» e «no período»: pode ser mais de uma unidade."""
    m = TP._RX_UNIDADE.search(TP._maiusculas(objeto or ""))
    return m.group(1).strip(" ,.-") if m else ""


def _siglas(ts: list[dict]) -> set[str]:
    """As siglas de unidade que os próprios termos escrevem («- HERCRUZ», «(HEAL)»), em dois ou mais processos."""
    vistas: dict[str, set] = defaultdict(set)
    for t in ts:
        for s in _RX_SIGLA_UNIDADE.findall(_trecho_do_lugar(t["objeto"])):
            vistas[s].add(t["processo"])
    return {s for s, ps in vistas.items() if len(ps) > 1 and s not in _FORA_DO_NOME}


_NAO_E_NOME = {"MANUTENCAO", "UPAS"}


def _nomes(ts: list[dict]) -> list[re.Pattern]:
    """O nome inteiro de cada unidade que os termos citam em dois ou mais processos, do mais longo ao mais curto. 26/12/2026: de «para a
    manutenção na UPA» e «para as UPAs» sobrava MANUTENCAO e UPAS, e todo contrato de manutenção «nomeava» uma unidade."""
    vistos: dict[str, set] = defaultdict(set)
    for t in ts:
        if _RX_TIPO_UNIDADE.search(lugar := _lugar(t["objeto"])) and (rx := _rx_unidade(lugar)) and \
                set(re.findall(r"\b[A-Z]{4,}\b", lugar)) - _FORA_DO_NOME - _NAO_E_NOME:
            vistos[rx.pattern].add(t["processo"])
    return [re.compile(p) for p in sorted((p for p, ps in vistos.items() if len(ps) > 1), key=lambda p: (-len(p), p))]


_COMUNS = _FORA_DO_NOME | {"HOSPITALAR", "SERVICO", "SERVICOS", "ATENDIMENTO", "MEDICO", "MEDICOS", "APOIO", "GERAL", "MOVEL", "URGENCIA", "ESTADUAIS", "HOSPITAIS"}


def _quantas_unidades(contrato: str, nomes: list[re.Pattern]) -> int:
    """Lugares distintos que o contrato nomeia; `nomes` vem do mais longo ao mais curto, e o apelido do mesmo lugar não conta de novo."""
    n = 0
    for rx in nomes:
        contrato, k = rx.subn(" ", contrato)
        n += bool(k)
    return n


def _unidade_do_fim(contrato: str, nomes: list[re.Pattern]) -> str:
    """«nas Unidades de Pronto Atendimento (UPAs) - UPA Niterói»: o fim diz qual é, se o começo não nomeia outra."""
    fim = re.search(r"- ((?:UPA|HOSPITAL|INSTITUTO)\b[^-]{3,60})$", contrato)
    return fim[1] if fim and not any(rx.search(contrato[:fim.start()]) for rx in nomes) else ""


def _outra_unidade(trecho: str, contrato: str, siglas: set[str], nomes: list[re.Pattern] = ()) -> bool:
    """O contrato NOMEIA unidade e nenhuma é a do termo. 25/12/2026: contrato da UPA Realengo contava contra 29 termos de outros
    lugares. Na dúvida (contrato que vale para todas, termo sem unidade, uma palavra do nome em comum) é False: fica a conferir."""
    contrato = _unidade_do_fim(contrato, nomes) or contrato
    palavras = set(re.findall(r"[A-Z]+", contrato))
    if _RX_TODAS.search(contrato) or not (_RX_TIPO_UNIDADE.search(contrato) or siglas & palavras):
        return False
    if not _RX_TIPO_UNIDADE.search(trecho):
        return False
    # cita a própria unidade do termo; sem isto o nome composto de outro termo («Realengo, Bangu») a apagava do contrato abaixo
    if (dela := _rx_unidade(re.split(r" - |\(|,", trecho)[0])) and dela.search(contrato):
        return False
    nome = {p for p in re.findall(r"[A-Z]{4,}|\b(?:AME|NAT|TIH)\b", trecho) if p not in _COMUNS}
    # tira do contrato o nome inteiro das OUTRAS unidades: «Ricardo de Albuquerque» e «Santa Cruz» não são o Ricardo Cruz
    resto = contrato
    for rx in nomes:
        if not rx.search(trecho):
            resto = rx.sub(" ", resto)
    if nome and not nome & set(re.findall(r"[A-Z]+", resto)):
        return True
    if not nome and "SEDE" in trecho and "SEDE" not in palavras:
        return True
    m = re.search(r"\bUPA (?:24 ?H(?:ORAS)? )?-? ?([A-Z ]+?) ([IVX]{1,4})$", trecho)            # Campo Grande I não é a Campo Grande II
    if not m or not (n := re.findall(rf"\b{m[1]} ([IVX]{{1,4}})\b", contrato)):
        return False
    return m[2] not in n


def _certame(processo: str | None) -> str:
    """O processo sem a letra ou o número do lote: «SEI-080002/000749/H/2024» → «080002/000749/2024»."""
    p = re.sub(r"^SEI-?", "", str(processo or "").strip())
    m = re.match(r"(\d{6}/\d{6})[/-]\w+/(\d{4})", p)
    return f"{m[1]}/{m[2]}" if m else p


def _entre_parenteses(objeto: str | None) -> frozenset[str]:
    """Os nomes próprios do serviço que o termo põe entre parênteses, antes de dizer a unidade."""
    m = _RX_SERVICO.search(TP._maiusculas(objeto or ""))
    return frozenset(w for p in re.findall(r"\(([^)]*)\)", m[1] if m else "") for w in _palavras(p)) - _GENERICAS


def contrato_vigente(con: sqlite3.Connection, ts: list[dict]) -> list[dict]:
    """Contrato da mesma empresa e do mesmo órgão, com 2+ palavras do objeto em comum, valendo do começo ao fim do período."""
    from tools.doerj_tac_favorecimento import ug_do_orgao
    docs = {t["cnpj"][:8] for t in ts if t["cnpj"]}
    por: dict[str, list[tuple]] = defaultdict(list)
    janelas = janelas_contratuais(con)
    irmaos: dict[tuple, set] = defaultdict(set)
    for cnpj, uni, obj, a, b, st, num, proc, forn, val in con.execute(
            "SELECT cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo, fornecedor, valor_contrato FROM contratos_tcerj"):
        irmaos[_certame(proc), TP._maiusculas(obj or "")].add(num)
        raiz, a, b = re.sub(r"\D", "", str(cnpj or ""))[:8], *janelas.get(num, (_dia(a), _dia(b)))
        if raiz in docs and a and b and str(st or "") != "Cancelado":
            por[raiz].append((ug_do_orgao(uni or ""), uni, _palavras(obj), a, b, num, proc, obj, forn or "", float(val or 0)))
    out, siglas, nomes = [], _siglas(ts), _nomes(ts)
    lidos: dict[str, tuple[str, bool, frozenset]] = {}

    def alvo(c) -> tuple[str, bool, frozenset]:
        """(objeto que diz a unidade, vale como prova, palavras do objeto publicado). 25/12/2026, SEI-080002/000749/2024: um contrato por
        lote (B a K), cada um de UMA UPA, e todos com o objeto que lista as onze; a UPA do lote está no extrato do Diário. Sem extrato,
        fica a conferir. O extrato também diz a unidade quando o cadastro não a diz."""
        if c[5] not in lidos:
            o = TP._maiusculas(c[7] or "")
            o = _unidade_do_fim(o, nomes) or o
            lote = len(irmaos[_certame(c[6]), o]) > 1 and _quantas_unidades(o, nomes) > 1
            pub = objeto_publicado(con, c[8], c[9]) if c[9] else ""
            n = _quantas_unidades(pub, nomes)
            if not n and (lote or _RX_TODAS.search(o) or not _quantas_unidades(o, nomes)) and (do_processo := objeto_do_processo(con, c[8], c[6])):
                pub, n = do_processo, _quantas_unidades(do_processo, nomes)
            usa = bool(n or siglas & set(re.findall(r"[A-Z]+", pub))) and bool(lote or _RX_TODAS.search(o) or not _quantas_unidades(o, nomes))
            # dois lotes de mesmo valor trazem dois extratos: não se sabe qual é o deste contrato
            lidos[c[5]] = (pub if usa else o, usa and n < 2 if lote else True, _palavras(pub))
        return lidos[c[5]]

    def cobre(t: dict, c) -> bool | None:
        """O contrato de ventiladores não cobre o monitor: o cadastro diz «equipamentos», o extrato diz quais. None = o termo não diz
        qual é o equipamento, e fica a conferir."""
        pub = alvo(c)[2]
        # «locação de equipamentos (videolaparoscopia)»: o que está entre parênteses diz qual é
        if pub and (qual := _entre_parenteses(t["objeto"])) and not any(a[:7] == b[:7] for a in qual for b in pub):
            return False
        if not pub or len(t["servico"] & pub) >= min(2, len(t["servico"])):
            return True
        return False if t["servico"] - _GENERICAS else None

    paralelo: dict[tuple, list[dict]] = defaultdict(list)
    for t in ts:
        if not (t["cnpj"] and t["periodo"] and t["servico"]):
            continue
        ini, fim = _janela(t)
        ug = ug_do_orgao(t["orgao"] or "")
        ser = [c for c in por.get(t["cnpj"][:8], ()) if ug and ug == c[0] and c[3] <= ini and c[4] >= fim
               and len(t["servico"] & c[2]) >= min(2, len(t["servico"])) and cobre(t, c) is not False]
        if not ser:
            continue
        rx, trecho = _rx_unidade(_lugar(t["objeto"])), _trecho_do_lugar(t["objeto"])
        # a sigla vale como o nome: o contrato escreve «HERCRUZ» e o termo «Hospital Estadual Ricardo Cruz - HERCRUZ»
        dele = siglas & set(_RX_SIGLA_UNIDADE.findall(trecho)[:1])
        mesma = [c for c in ser if cobre(t, c) and (o := alvo(c))[1] and o[0] and (rx and rx.search(o[0]) or dele & set(re.findall(r"[A-Z]+", o[0])))]
        if mesma:
            _, uni, _, a, b, num, proc, obj, _, _ = mesma[0]
            out.append(_achado("contrato_vigente", [t], t["valor"],
                               f"Contrato {num} ({_ate(proc, 60)}), de {a:%d/%m/%Y} a {b:%d/%m/%Y}, valia no período indenizado e cita a mesma unidade; objeto: {_ate(obj, 200)}",
                               "Ler o contrato: se cobre este serviço, ele tinha contrato e foi pago por fora dele, sem o limite de aditivo."))
        elif resta := [c for c in ser if not _outra_unidade(trecho, alvo(c)[0], siglas, nomes)]:
            paralelo[resta[0]].append(t)
    for (_, uni, _, a, b, num, proc, obj, _, _), g in paralelo.items():
        out.append(_achado("contrato_paralelo", g, sum(t["valor"] for t in g),
                           f"Com o contrato {num} em vigor ({a:%d/%m/%Y} a {b:%d/%m/%Y}), a empresa teve {len(g)} termo(s) do mesmo tipo de serviço; objeto do contrato: {_ate(obj, 140)}",
                           "Ver quais unidades o contrato cobre: termo de unidade coberta é pagamento por fora do contrato."))
    return out


# só o serviço cuja quantidade é de postos e cabe num contrato por unidade: médico sai por especialidade e lote, e a comparação dá falso
_RX_APOIO = re.compile(r"APOIO (?:TECNICO )?(?:E )?ASSISTENC")


def preco_acima_do_contrato(con: sqlite3.Connection, ts: list[dict]) -> list[dict]:
    """01/01/2027, Conserv Iguaçu na UPA Santa Cruz: por termo, 1,40 vez a mensalidade do contrato 2025003201, do mesmo serviço e da mesma unidade.
    Compara o termo de mês inteiro com o contrato, de qualquer empresa, que nomeia só aquela unidade e começa depois ou termina antes em até 200
    dias. Acende com dois meses ou mais, 20% acima; o valor é só a diferença. O contrato mais perto do mês é o que vale.
    Lido (080002/019031/2024, UPA Ricardo de Albuquerque, R$ 957.373,45): a planilha 82925245 compara os 127 postos só com três propostas do processo
    emergencial 080002/004743/2024 (R$ 898 mil a R$ 974 mil); contratos saídos desse processo ficaram em R$ 721 mil, e o da própria UPA em R$ 764 mil.
    Medido na VM-1 sobre `doerj_tac` e `contratos_tcerj`: 13 pares empresa × contrato, 7 empresas. Na UPA Irajá a diferença é de preço:
    a cotação de 2024 e a planilha de 2026 (080002/005637/2026, 126345956) têm os mesmos 129 postos, a R$ 990.865,49 e R$ 768.017,17."""
    from tools.doerj_tac_favorecimento import ug_do_orgao
    janelas, nomes, por = janelas_contratuais(con), _nomes(ts), defaultdict(dict)
    for uni, obj, a, b, st, num, forn, val in con.execute(
            "SELECT unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, fornecedor, valor_contrato FROM contratos_tcerj"):
        o, (a, b) = TP._maiusculas(obj or ""), janelas.get(num, (_dia(a), _dia(b)))
        if (_RX_APOIO.search(o) and a and b and val and st != "Cancelado" and (b - a).days >= 80 and not _RX_TODAS.search(o)
                and _quantas_unidades(o, nomes) == 1):
            por[ug_do_orgao(uni or "")][num] = (a, b, float(val) / ((b - a).days / 30.4), num, forn or "", o)
    grupos: dict[tuple, list[tuple[float, dict]]] = defaultdict(list)
    for t in ts:
        ini, fim = _janela(t) if t["periodo"] else (None, None)
        rx = _rx_unidade(_lugar(t["objeto"]))
        if not (ini and rx and t["periodo"][0] == t["periodo"][1] and (fim - ini).days >= 25 and _RX_APOIO.search(TP._maiusculas(t["objeto"]))):
            continue
        perto = [(d, c) for c in por.get(ug_do_orgao(t["orgao"] or ""), {}).values()
                 if 0 < (d := max((c[0] - fim).days, (ini - c[1]).days)) <= 200 and rx.search(c[5])]
        if perto and t["valor"] >= 1.2 * (c := min(perto)[1])[2]:
            grupos[c, t["chave"]].append((t["valor"] - c[2], t))
    return [_achado("acima_do_contrato", [t for _, t in g], sum(d for d, _ in g),
                    f"{len(g)} termos custaram em média {_moeda(sum(t['valor'] for _, t in g) / len(g))} por mês; o contrato {c[3]} ({_ate(c[4], 50)}, {c[0]:%d/%m/%Y} a "
                    f"{c[1]:%d/%m/%Y}), do mesmo serviço na mesma unidade, sai por {_moeda(c[2])}.",
                    "Comparar os postos do termo com os do contrato: se a quantidade é a mesma, a diferença é indício de sobrepreço; se não é, falta quem autorizou o acréscimo.")
            for (c, _), g in grupos.items() if len({t["periodo"] for _, t in g}) >= 2]


# palavras que sozinhas não dizem QUAL é o serviço: «locação de equipamento médico» serve para um monitor e para um tomógrafo
_GENERICAS = {"LOCACAO", "EQUIPAMENTO", "EQUIPAMENTOS", "MEDICO", "MEDICOS", "HOSPITALAR", "HOSPITALARES", "LOCAL", "APOIO", "GERAL", "MATERIAL",
              "MATERIAIS", "GESTAO", "MANUTENCAO", "TECNICO", "TECNICOS", "OPERACIONAL", "CONTINUADA", "CONTINUOS", "PROFISSIONAIS", "REALIZACAO",
              "EXECUCAO", "INSUMOS", "INSTALACAO", "PREVENTIVA", "CORRETIVA", "ATENDIMENTO",
              "LABORATORIAL", "LABORATORIAIS", "LABORATORIO", "JUNTO", "REAGENTES", "EXAMES"}


def contrato_de_outra(con: sqlite3.Connection, ts: list[dict]) -> list[dict]:
    """O serviço estava contratado com OUTRA empresa para a mesma unidade e foi pago por termo a esta. 25/12/2026, HERCRUZ: 159
    monitores contratados com a MTB a R$ 623,68 e 140 pagos à VLS, por termo, a R$ 1.400,00. Só vale o contrato que nomeia essa
    única unidade (o que lista onze UPAs é um lote só e não diz de qual) e cujo valor mensal é da ordem do termo."""
    from tools.doerj_tac_favorecimento import ug_do_orgao
    por, janelas = defaultdict(list), janelas_contratuais(con)
    for cnpj, uni, obj, a, b, st, num, proc, forn, val in con.execute(
            "SELECT cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo, fornecedor, valor_contrato FROM contratos_tcerj"):
        a, b = janelas.get(num, (_dia(a), _dia(b)))
        o = TP._maiusculas(obj or "")
        if a and b and val and str(st or "") != "Cancelado" and not o.strip().startswith("AQUISI") and not _RX_TODAS.search(o):
            por[ug_do_orgao(uni or "")].append((re.sub(r"\D", "", str(cnpj or ""))[:8], _palavras(obj), a, b, num, proc, forn,
                                                float(val) / max(1, round((b - a).days / 30.4)), o))
    siglas, nomes, g = _siglas(ts), _nomes(ts), defaultdict(list)
    for t in ts:
        proprias = t["servico"] - _GENERICAS
        rx = _rx_unidade(_lugar(t["objeto"]))
        if not (t["cnpj"] and t["periodo"] and proprias and (ug := ug_do_orgao(t["orgao"] or ""))):
            continue
        ini, fim = _janela(t)
        mensal = t["valor"] / (t["periodo"][1] - t["periodo"][0] + 1)
        dele = siglas & set(_RX_SIGLA_UNIDADE.findall(_trecho_do_lugar(t["objeto"]))[:1])
        for c in por.get(ug, ()):
            if c[0] == t["cnpj"][:8] or not (c[2] <= ini and c[3] >= fim and 0.4 <= mensal / c[7] <= 2.5):
                continue
            if len(proprias & c[1]) < min(2, len(proprias)):
                continue
            if not (rx and rx.search(c[8]) or dele & set(re.findall(r"[A-Z]+", c[8]))):
                continue
            # «UPA Nova Iguaçu II (Botafogo)»: Botafogo ali é o bairro (Diário de 19/12/2024), e não a UPA Botafogo da capital
            if rx and not rx.search(re.sub(r"(UPA [A-Z0-9 ]+)\([A-Z ]+\)", r"\1", c[8])):
                continue
            resto = rx.sub(" ", c[8]) if rx else c[8]
            if not any(n.search(resto) for n in nomes if not dele or not n.search(_trecho_do_lugar(t["objeto"]))):
                g[c, t["cnpj"][:8]].append(t)
    out = []
    for ((_, _, a, b, num, proc, forn, mes, _), _), lista in g.items():
        out.append(_achado("contrato_de_outra", lista, sum(t["valor"] for t in lista),
                           f"{forn} tinha o contrato {num} ({_ate(proc, 60)}), de {a:%d/%m/%Y} a {b:%d/%m/%Y}, {_moeda(mes)} por mês, para o mesmo serviço nesta "
                           f"unidade; mesmo assim, {len(lista)} termo(s) foram pagos ou reconhecidos a outra empresa.",
                           "Ver se o contrato foi rescindido ou não foi executado, por quê, e comparar o preço unitário e a quantidade."))
    return out


def da_empresa(con: sqlite3.Connection, ts: list[dict]) -> list[dict]:
    from compliance_agent.sancao_abrangencia import sql_campos_ceis, veda_ente
    abertura = {re.sub(r"\D", "", c)[:8]: _dia(a) for c, a in con.execute("SELECT cnpj, abertura_empresa FROM receita_credor WHERE abertura_empresa IS NOT NULL")}
    raizes = {t["cnpj"][:8] for t in ts if t["cnpj"]}
    cols = ("cadastro", "cpf_cnpj", "nome", "categoria", "data_inicio", "data_fim", "orgao", "uf", "fundamentacao", "abrangencia",
            "esfera_sancionador", "data_publicacao")
    sanc: dict[str, list[dict]] = defaultdict(list)
    for r in con.execute(f"SELECT cadastro, cpf_cnpj, nome, categoria, data_inicio, data_fim, orgao, uf, fundamentacao, {sql_campos_ceis(con)} FROM sancoes_federais"):
        s = dict(zip(cols, r))
        d = re.sub(r"\D", "", str(s["cpf_cnpj"] or ""))
        if len(d) == 14 and d[:8] in raizes and veda_ente(s, "estadual", "RJ")["veda"]:
            sanc[d[:8]].append(s)
    for ss in sanc.values():                                     # a mais antiga primeiro: a IASE tinha impedimento de 02/2025 e saía só a punição de 2026
        ss.sort(key=lambda s: str(s["data_inicio"] or "9"))
    nova: dict[str, list[dict]] = defaultdict(list)
    punida: dict[tuple[str, str], list[tuple[dict, dict]]] = defaultdict(list)
    for t in ts:
        raiz = (t["cnpj"] or "")[:8]
        if not raiz:
            continue
        if t["periodo"] and (a := abertura.get(raiz)):
            d = (date(t["periodo"][0] // 12, t["periodo"][0] % 12 + 1, 1) - a).days
            if -31 <= d < DIAS_NOVA:
                nova[raiz].append(t)
        ref = t["assinado"] or _dia(t["doe"])
        for s in sanc.get(raiz, ()):
            i, f = _dia(s["data_inicio"]), _dia(s["data_fim"])
            if ref and i and i <= ref and (f is None or ref <= f):
                # 25/12/2026: pagar serviço anterior à punição não é o mesmo que contratar empresa já punida
                durante = t["periodo"] and t["periodo"][1] >= i.year * 12 + i.month - 1
                punida[raiz, "sancionada" if durante else "sancionada_depois"].append((t, s))
                break
    out = [_achado("empresa_nova", g, sum(t["valor"] for t in g), f"Empresa aberta em {abertura[r]:%d/%m/%Y}; {len(g)} termo(s) no primeiro ano de vida.",
                   "Ver a capacidade técnica exigida e de quem a empresa herdou o serviço.") for r, g in nova.items()]
    for (_, regra), g in punida.items():
        s = g[0][1]
        out.append(_achado(regra, [t for t, _ in g], sum(t["valor"] for t, _ in g),
                           f"{s['cadastro']}: {s['categoria']}, por {s['orgao']}, desde {_dia(s['data_inicio']):%d/%m/%Y}"
                           + (f" até {f:%d/%m/%Y}." if (f := _dia(s["data_fim"])) else ", sem fim informado.")
                           + (" O serviço indenizado é anterior à punição, ou o termo não diz o período." if regra == "sancionada_depois" else ""),
                           "Conferir na publicação se a sanção alcança o Estado do RJ e se estava suspensa por decisão judicial."))
    return out


def com_cnpj(con: sqlite3.Connection, ts: list[dict]) -> None:
    """Completa o CNPJ do termo com o provado por `empresas_dos_tacs` (nome igual ou credor do processo)."""
    from tools.doerj_tac_favorecimento import empresas_dos_tacs
    de = {nome_empresa(e["fornecedor"]): e["cnpj"] for e in empresas_dos_tacs(con, 1) if e["cnpj"]}
    for t in ts:
        t["cnpj"] = re.sub(r"\D", "", t["cnpj"] or "") or de.get(t["chave"])


def conferidos(achados: list[dict], lidos: list[dict]) -> tuple[list[dict], list[dict]]:
    """(achados que ficam, explicados) segundo `config/tac_conferidos.yaml`. O registro só vale se cobre TODOS os processos
    (menos no paralelo, em que cada termo se explica sozinho)."""
    ficam, explicados = [], []
    lido = {(x["regra"], p): x for x in lidos if x["resultado"] == "explicado" for p in x["processos"]}
    for a in achados:
        # o paralelo junta termos de unidades diferentes sob um contrato: o que já se leu sai do grupo, e o resto continua
        if a["regra"] == "contrato_paralelo" and len(resta := [t for t in a["termos"] if (a["regra"], t["processo"]) not in lido]) < len(a["termos"]):
            saem = [t for t in a["termos"] if t not in resta]
            notas = " ".join(dict.fromkeys(lido[a["regra"], t["processo"]]["nota"] for t in saem))
            explicados.append(a | {"termos": saem, "valor": round(sum(t["valor"] for t in saem), 2), "texto": f"{a['texto']} Lido nos autos: {notas}"})
            if not resta:                          # tudo lido, ainda que em registros diferentes
                continue
            a = a | {"termos": resta, "valor": round(sum(t["valor"] for t in resta), 2),
                     "texto": a["texto"].replace(f"{len(a['termos'])} termo(s)", f"{len(resta)} termo(s)")}
        partes = [a]
        if a["regra"] == "contrato_paralelo":      # o termo confirmado ganha linha própria: no meio do grupo a leitura dele não aparecia
            for x in (x for x in lidos if x["regra"] == a["regra"] and x["resultado"] == "confirmado"):
                sim, nao = [t for t in a["termos"] if t["processo"] in x["processos"]], [t for t in a["termos"] if t["processo"] not in x["processos"]]
                if sim and nao:
                    partes.append(a | {"termos": sim, "valor": round(sum(t["valor"] for t in sim), 2), "texto": a["texto"].replace(f"{len(a['termos'])} termo(s)", f"{len(sim)} termo(s)")})
                    a = partes[0] = a | {"termos": nao, "valor": round(sum(t["valor"] for t in nao), 2), "texto": a["texto"].replace(f"{len(a['termos'])} termo(s)", f"{len(nao)} termo(s)")}
        for a in partes:
            ps = {t["processo"] for t in a["termos"]}
            x = next((x for x in lidos if x["regra"] == a["regra"] and ps <= set(x["processos"])), None)
            if x:
                a["texto"] += f" Lido nos autos em {x['em']:%d/%m/%Y}: {x['nota']}"
            (explicados if x and x["resultado"] == "explicado" else ficam).append(a)
    return ficam, explicados


def apurar(con: sqlite3.Connection, lidos: list[dict] | None = None) -> dict:
    ts = termos(con)
    com_cnpj(con, ts)
    pagos = pagamentos(con, {t["processo"] for t in ts})
    achados = repetidos(ts, pagos) + do_processo(ts, pagos) + divida_antiga(ts) + valor_saltou(ts) + cresceu_sem_contrato(ts) + consumo_no_teto(ts) + contrato_vigente(con, ts) + preco_acima_do_contrato(con, ts) + contrato_de_outra(con, ts) + da_empresa(con, ts)
    lidos = yaml.safe_load((RAIZ / "config" / "tac_conferidos.yaml").read_text(encoding="utf-8")) if lidos is None else lidos
    achados, explicados = conferidos(achados, lidos)
    ordem = {"forte": 0, "medio": 1, "a_conferir": 2}
    achados.sort(key=lambda a: (ordem[a["nivel"]], -a["valor"]))
    cob = {"termos": len(ts), "com_periodo": sum(bool(t["periodo"]) for t in ts), "com_unidade": sum(bool(t["unidade"]) for t in ts),
           "com_cnpj": sum(bool(t["cnpj"]) for t in ts), "com_assinatura": sum(bool(t["assinado"]) for t in ts),
           "com_ob_paga": sum(bool(_do_credor(t, pagos.get(t["processo"], []))) for t in ts)}
    por = {r: {"casos": sum(a["regra"] == r for a in achados), "valor": round(sum(a["valor"] for a in achados if a["regra"] == r), 2)} for r in NIVEL}
    return {"gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "cobertura": cob, "por_regra": por, "achados": achados, "explicados": explicados}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compliance_agent.tac_irregularidades")
    ap.add_argument("--db", default=str(RAIZ / "data" / "compliance.db"))
    ap.add_argument("--saida", default=str(RAIZ / "data" / "tac_irregularidades.json"))
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        r = apurar(con)
    finally:
        con.close()
    tmp = Path(a.saida + ".tmp")
    tmp.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    tmp.replace(a.saida)
    print("tac_irregularidades: " + json.dumps({"cobertura": r["cobertura"], "por_regra": r["por_regra"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
