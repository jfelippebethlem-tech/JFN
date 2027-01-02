"""QUEM TRABALHA pela contratada paga sem contrato: o agente público na folha de ponto ou na escala da empresa (24/12/2026). Sem IA.

Nasceu de um caso lido à mão: o diretor-geral e o diretor assistencial de um hospital estavam na escala da empresa que o hospital
pagava por termo de ajuste (TAC). Os detectores da casa olham o SÓCIO (`c8_servidor_socio`); aqui é quem presta o serviço.
Lei 14.133/2021, art. 9º, § 1º: agente público do órgão contratante não participa, nem indiretamente, da execução do contrato.

Três passos, cada um onde o dado está:
  alvos     (VM-1)     TACs pagos, com empresa e mês do serviço  → `tac_alvo`
  ler       (it-campo) CPF válido e as letras em volta, por documento → `tac_pessoa` (só os dígitos 4–9, os que a folha publica)
  cruzar    (VM-1)     nome E dígitos iguais aos da folha do Estado NO MÊS do serviço → data/pessoas_tac.json

Dois cuidados que vieram dos erros do primeiro ensaio: a escala é PREVISÃO e não prova presença (só a folha assinada prova), e
contrato social ou relação de pessoal de outro órgão no processo não é gente da contratada. Médico pode acumular dois cargos
(CF, art. 37, XVI, c): por isso só cargo de DIREÇÃO ou em COMISSÃO vira indício; o resto é contado, não apontado.

    python -m compliance_agent.pessoas_tac alvos|ler|cruzar
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from typing import Iterable

from compliance_agent import inss_socios, tac_apuracao
from compliance_agent.atesto_sem_cargo import atesto_sem_cargo
from compliance_agent.diretor_socio import diretor_na_escala, diretor_socio
from compliance_agent.identidade_pessoa import COMPATIVEL, comparar_cpf, normalizar_nome, posicoes_folha

_REPO = Path(__file__).resolve().parent.parent
SAIDA = _REPO / "data" / "pessoas_tac.json"
FONTE = "gesperj_estado"
MIN_NOME = 3              # termos do nome: dois casam com gente demais
LOTE = 200
MIN_LISTA = 5             # CPFs num documento sem título de folha nem de escala para ele contar como relação de pessoal
RESSALVA = ("Indício a apurar, não acusação. Nome e seis dígitos do CPF iguais aos da folha do Estado no mês do serviço. A escala é "
            "previsão: só a folha assinada mostra presença. Guia de FGTS e relação bancária mostram EMPREGO na empresa, não onde a "
            "pessoa trabalhou. Pode haver autorização, cessão ou homônimo.")
ORGAO_DO_PROCESSO = {"080002": "FUNDACAO SAUDE", "080001": "SECRETARIA DE ESTADO DE SAUDE"}
_RX_CPF = re.compile(r"(?<!\d)(\d{3})\s?[.,]?\s?(\d{3})\s?[.,]?\s?(\d{3})\s?[-.–]?\s?(\d{2})(?!\d)")
_RX_COMP = re.compile(r"(?<![\d/])(0[1-9]|1[0-2])/(20\d\d)(?!\d)")
_RX_DATA = re.compile(r"(?<!\d)([0-3]\d)/(0[1-9]|1[0-2])/(20\d\d)(?!\d)")
_RX_FORA = re.compile(r"CONTRATO SOCIAL|ALTERACAO CONTRATUAL|QUADRO SOCIETARIO|JUNTA COMERCIAL|PROCURACAO")
_RX_FOLHA = re.compile(r"CONTROLE DE PRODUCAO|(?:FOLHA|REGISTRO|CONTROLE|CARTAO|ESPELHO) (?:INDIVIDUAL )?DE (?:PONTO|FREQUENCIA|PRESENCA)")
_RX_ESCALA = re.compile(r"\bESCALA\b")
# «conforme atesto constante» só CITA o atesto; aqui conta o papel que atesta e o que autoriza
_RX_ATESTO = re.compile(r"\bATEST(?:O|AMOS)(?: PARA \w+ \w+(?: \w+)?)? QUE\b|MEMBROS DA COMISSAO DE FISCALIZACAO")
# só como TÍTULO: o índice de peças do processo também escreve «Atestado de Realização de Serviços 131731614»
_RX_TITULO_ATESTO = re.compile(r"ATESTADO DE REALIZACAO")
_RX_AUTORIZA = re.compile(r"\bAUTORIZO (?:A|O) (?:PAGAMENTO|EMISSAO|LIQUIDACAO|DESPESA|EXECUCAO)|APROVO E AUTORIZO|SOLICITO A EMISSAO DA NOTA DE EMPENHO")
PERTO = 12_000
_RX_HORARIO = re.compile(r"((?:[A-ZÀ-Ú][A-ZÀ-Ú'.]{0,19} ){3,8})\d{1,2}:\d\d \d{1,2}:\d\d")
# o cargo pode ter vírgula: «Presidente, Substituto» (24/12/2026: o substituto que atestava não era lido)
_RX_ASSINA = re.compile(r"assinado\s+eletronicamente\s+por\s+([^,;\d]{8,90}),\s*([^;]{3,90}?),\s*em\s+(\d\d)/(\d\d)/(20\d\d)", re.I)
_RX_DIRECAO = re.compile(r"\b(?:DIRETOR|SUPERINTENDENTE|PRESIDENTE|SUBSECRETARIO|SECRETARIO DE ESTADO)")


def _dv_ok(s: str) -> bool:
    if len(set(s)) == 1:
        return False
    return all(sum(int(a) * b for a, b in zip(s, range(n + 1, 1, -1))) * 10 % 11 % 10 == int(s[n]) for n in (9, 10))


def peca(texto: str, n_cpf: int) -> str | None:
    """folha | escala | lista, ou None quando o documento não é relação de quem trabalhou."""
    t = normalizar_nome(texto)
    if _RX_FORA.search(t):
        return None
    if _RX_FOLHA.search(t):
        return "folha"
    if _RX_ESCALA.search(t):
        return "escala"
    return "lista" if n_cpf >= MIN_LISTA else None


def _mes_ao_lado(antes: str, depois: str) -> str:
    """Mês do salário escrito junto do CPF: a competência da guia de FGTS ou, no extrato do banco, a data do pagamento (até o
    dia 10 paga o mês anterior; do dia 25 em diante, o próprio). '' quando o documento não diz."""
    antes = antes.split(None, 1)[-1] if antes else ""       # a janela pode cortar «20/08/2026» e deixar «08/2026» na ponta
    if m := _RX_COMP.search(depois[:25]):
        return f"{m[2]}-{m[1]}"
    if m := (_RX_COMP.findall(antes) or [None])[-1]:
        return f"{m[1]}-{m[0]}"
    if m := _RX_DATA.search(depois):
        d, n = int(m[1]), int(m[3]) * 12 + int(m[2]) - 1
        if re.match(r"\s*Mensal", depois[m.end():], re.I):    # guia de FGTS: o depósito mensal vence no mês seguinte ao do salário
            return _mes(n - 1)
        if d <= 10 or d >= 25:
            return _mes(n - (d <= 10))
    return ""


def _mes(n: int) -> str:
    return f"{n // 12}-{n % 12 + 1:02d}"


def _num(mes: str) -> int:
    return int(mes[:4]) * 12 + int(mes[5:7]) - 1


def pessoas(texto: str) -> list[tuple[str, str, str, str]]:
    """[(dígitos 4–9 do CPF, letras em volta, peça, mês)]. CPF com dígito verificador errado é leitura ruim e não entra."""
    ach: dict[tuple[str, str], str] = {}
    for m in _RX_CPF.finditer(texto):
        s = "".join(m.groups())
        if _dv_ok(s):
            mes = _mes_ao_lado(texto[max(0, m.start() - 90):m.start()], texto[m.end():m.end() + 90])
            ach.setdefault((s, mes), normalizar_nome(texto[max(0, m.start() - 60):m.end() + 110]))
    p = peca(texto, len({s for s, _ in ach}))
    return [(s[3:9], ctx, p, mes if p == "lista" else "") for (s, mes), ctx in ach.items()] if p else []


def atestos(texto: str) -> list[tuple[str, str, str, str]]:
    """[(nome, cargo, AAAA-MM-DD, atestou|autorizou)] de quem assinou o papel que atesta o serviço ou autoriza o pagamento.
    «Usuário externo» é a própria empresa assinando."""
    ass = {normalizar_nome(m[1]): (normalizar_nome(m[2]), f"{m[5]}-{m[4]}-{m[3]}", m.start()) for m in _RX_ASSINA.finditer(texto)}
    if not ass:
        return []
    titulo = _RX_TITULO_ATESTO.search(normalizar_nome(texto[:400])[:200])
    out = []
    for n, (c, em, pos) in ass.items():
        # papel longo é volume de anexos: a frase tem de estar perto da assinatura (pesquisa de preços de 2,3 mi de letras virava «autorizou»)
        t = normalizar_nome(texto if len(texto) <= PERTO else texto[max(0, pos - PERTO):pos])
        papel = "atestou" if titulo or _RX_ATESTO.search(t) else "autorizou" if _RX_AUTORIZA.search(t) else None
        if papel and len(n.split()) >= MIN_NOME and "EXTERNO" not in c:
            out.append((n, c, em, papel))
    return out


def horarios(texto: str) -> dict[str, int]:
    """Nome → quantas linhas com entrada E saída ao lado dele (escala, relatório diário, folha). Sem hora ao lado é carimbo ou rubrica."""
    out: dict[str, int] = {}
    for m in _RX_HORARIO.finditer(" ".join(texto.split())):
        n = normalizar_nome(m[1])
        if len(n.split()) >= MIN_NOME:
            out[n] = out.get(n, 0) + 1
    return out


def nomeia(contexto: str, nome: str) -> bool:
    """O nome INTEIRO da folha está escrito junto do CPF."""
    n = normalizar_nome(nome)
    return len(n.split()) >= MIN_NOME and f" {n} " in f" {contexto} "


def alvos(fonte: sqlite3.Connection) -> list[tuple]:
    from compliance_agent import tac_pago as T
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.reincidencia import credores
    from compliance_agent.tac_irregularidades import pagamentos
    termos: dict[str, list[tuple]] = {}
    for proc, objeto, valor, publicado in fonte.execute("SELECT processo, objeto, valor, data_doe FROM doerj_tac WHERE processo <> '' AND valor > 0"):
        if k := PID.chave_processo(proc):
            termos.setdefault(k, []).append((float(valor), T._periodo(T._maiusculas(objeto)), publicado))
    obs = pagamentos(fonte, set(termos))
    pagos = credores(fonte, {PID.chave_processo(p) for (p,) in fonte.execute("SELECT DISTINCT processo FROM doerj_tac WHERE processo <> ''")} - {None})
    per = {k: p for k, c in pagos.items() if (p := T.periodo_pago(termos.get(k, []), [
        (o["valor"], o["mes"], o["dia"]) for o in obs.get(k, []) if o["cnpj"][:8] == c["cnpj"][:8]]))}
    return [(k, c["cnpj"][:8], c["nome"], *((_mes(per[k][0]), _mes(per[k][1])) if k in per else (None, None)), c["pago"])
            for k, c in pagos.items() if c.get("cnpj") and c.get("pago")]


def gravar_alvos(con, linhas: list[tuple]) -> int:
    with con.transaction(), con.cursor() as cur:
        cur.execute("DELETE FROM tac_alvo")
        cur.executemany("INSERT INTO tac_alvo(processo, cnpj_raiz, empresa, de, ate, pago) VALUES (%s,%s,%s,%s,%s,%s)", linhas)
    return len(linhas)


_SQL_LER = """SELECT DISTINCT ON (a.ate, a.pago, t.processo, t.doc_id) t.processo, t.doc_id, t.parametros->>'lateral', t.parametros->>'lateral_sha'
 FROM transformacao t JOIN tac_alvo a USING (processo) WHERE t.tipo IN ('ocr', 'texto_nativo') AND t.parametros->>'lateral' IS NOT NULL
 ORDER BY a.ate DESC NULLS LAST, a.pago DESC, t.processo, t.doc_id, (t.tipo = 'ocr') DESC, t.id DESC"""


REGRA = 4          # tac_lido.regra: subir quando a leitura passar a tirar outra coisa do documento; o já lido é relido


def ler(con, prazo_s: float = 1500) -> dict:
    """Lê o que mudou desde a última vez. Texto que não está neste nó é CONTADO e fica para a próxima rodada."""
    from compliance_agent.aplicacao.estagios import texto as E5
    fim, r = time.monotonic() + prazo_s, {"lidos": 0, "pessoas": 0, "atestos": 0, "ausentes": 0, "de_outra_versao": 0, "faltam": 0}
    visto = {(p, d): s for p, d, s in con.execute("SELECT processo, doc_id, lateral_sha FROM tac_lido WHERE regra >= %s", (REGRA,))}
    pend = [x for x in con.execute(_SQL_LER).fetchall() if visto.get((x[0], x[1])) != x[3]]
    for i in range(0, len(pend), LOTE):              # o banco fica em outra máquina: uma ida por documento levava 2 h
        if time.monotonic() > fim:
            r["faltam"] = len(pend) - i
            break
        docs, gente, quem, hora, apura, socios = [], [], [], [], [], []
        for p, d, caminho, sha in pend[i:i + LOTE]:
            try:
                corpo = E5.corpo_lateral(caminho)
            except (OSError, E5.TextoIndisponivel):
                r["ausentes"] += 1
                continue
            if E5.sha256_bytes(corpo) != sha:
                r["de_outra_versao"] += 1
                continue
            lat = json.loads(corpo)
            docs.append((p, d, sha))
            t = E5.QUEBRA.join(lat["compostas"]) if lat.get("compostas") else E5.texto_composto(lat)
            gente += [(p, d, *x) for x in pessoas(t)]
            quem += [(p, d, *x) for x in atestos(t)]
            hora += [(p, d, n, v) for n, v in horarios(t).items()]
            if x := tac_apuracao.apuracao(t, p):
                apura.append((p, d, *x))
            if x := inss_socios.declaracao(t):
                socios.append((p, d, x))
        with con.transaction(), con.cursor() as cur:
            cur.executemany("DELETE FROM tac_pessoa WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO tac_pessoa(processo, doc_id, cpf6, contexto, peca, mes) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", gente)
            cur.executemany("DELETE FROM tac_atesto WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO tac_atesto(processo, doc_id, nome, cargo, em, papel) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", quem)
            cur.executemany("DELETE FROM tac_horario WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO tac_horario(processo, doc_id, nome, vezes) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", hora)
            cur.executemany("DELETE FROM tac_apuracao WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO tac_apuracao(processo, doc_id, estado, trecho) VALUES (%s,%s,%s,%s)", apura)
            cur.executemany("DELETE FROM tac_socios WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO tac_socios(processo, doc_id, diz) VALUES (%s,%s,%s)", socios)
            cur.executemany("INSERT INTO tac_lido(processo, doc_id, lateral_sha, regra) VALUES (%s,%s,%s,%s) ON CONFLICT (processo, doc_id) "
                            "DO UPDATE SET lateral_sha = excluded.lateral_sha, regra = excluded.regra", [(*x, REGRA) for x in docs])
        r["lidos"] += len(docs)
        r["pessoas"] += len(gente)
        r["atestos"] += len(quem)
    return r


def cruzar(fonte: sqlite3.Connection, linhas: Iterable[tuple]) -> dict:
    """`linhas` = (processo, cnpj_raiz, empresa, de, ate, pago, doc_id, cpf6, contexto, peca, mes). Um item por pessoa e empresa.
    Em ordem de `cpf6` a folha é lida uma vez por pessoa; só a da pessoa corrente fica na memória."""
    folha: dict[str, list] = {}
    ach: dict[tuple[str, str], dict] = {}
    outros, sem_mes, sem_folha, com = set(), set(), set(), set()
    meses = {m for (m,) in fonte.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte = ?", (FONTE,))}
    for proc, raiz, empresa, de, ate, pago, doc, cpf6, ctx, pc, mes in linhas:
        if not de and not mes:
            sem_mes.add(proc)
            continue
        if mes and (not de or _num(de) - 3 <= _num(mes) <= _num(ate) + 3):   # data longe do serviço é admissão ou outra coisa
            quando = {mes}
        else:
            quando = {_mes(n) for n in range(_num(de), _num(ate) + 1)} if de else set()
        if not quando & meses:                       # sem a folha daquele mês não se sabe: é INDISPONÍVEL, não zero
            sem_folha.add(proc)
            continue
        com.add(proc)
        if cpf6 not in folha:
            folha.clear()
            folha[cpf6] = fonte.execute("SELECT nome, cpf, orgao_nome, cargo, vinculo, competencia FROM registros_folha "
                                        "WHERE cpf = ? AND fonte = ?", (f"XX{cpf6}XXX", FONTE)).fetchall()
        for nome, cpf, orgao, cargo, vinculo, comp in folha[cpf6]:
            if comp not in quando or not nomeia(ctx, nome) or comparar_cpf(
                    {4 + i: ch for i, ch in enumerate(cpf6)}, posicoes_folha(cpf, FONTE, comp))[0] != COMPATIVEL:
                continue
            c, n = normalizar_nome(cargo), normalizar_nome(nome)
            comissao = "COMISS" in normalizar_nome(vinculo)
            if not (comissao or _RX_DIRECAO.search(c)):
                outros.add(n)
                continue
            x = ach.setdefault((cpf6, n, raiz), {
                "nome": nome, "cnpj_raiz": raiz, "empresa": empresa, "orgao": orgao, "cargo": cargo, "comissao": comissao,
                "direcao": bool(_RX_DIRECAO.search(c)), "do_orgao": False, "meses": set(), "pecas": set(), "processos": {}})
            x["meses"].add(comp)
            x["pecas"].add(pc)
            x["do_orgao"] |= ORGAO_DO_PROCESSO.get(proc[:6], "-") in normalizar_nome(orgao)
            x["processos"].setdefault(proc, {"processo": proc, "de": de, "pago": float(pago), "docs": set()})["docs"].add(doc)
            no_cargo = {f[5] for f in folha[cpf6] if normalizar_nome(f[0]) == n}
            # a folha tem mês furado: vale estar no cargo ANTES e DEPOIS, não no mês vizinho
            x["_borda"] = {m for m in x["meses"] if (min(meses) < m and min(no_cargo) >= m) or (max(meses) > m and max(no_cargo) <= m)}
    itens = []
    for x in ach.values():
        borda = x.pop("_borda")
        procs = sorted(({**p, "docs": sorted(p["docs"])} for p in x["processos"].values()), key=lambda p: -p["pago"])
        # entrou ou saiu do cargo no único mês em comum: pode ter sido empregado antes ou depois, e não ao mesmo tempo
        itens.append({**x, "meses": sorted(x["meses"]), "pecas": sorted(x["pecas"]), "processos": procs, "assinou": "folha" in x["pecas"],
                      "conferir_data": borda == x["meses"], "pago": round(sum(p["pago"] for p in procs), 2)})
    itens.sort(key=lambda x: (x["conferir_data"], not x["direcao"], not x["do_orgao"], not x["assinou"], -x["pago"], x["nome"]))
    return {"itens": itens, "pessoas": len({x["nome"] for x in itens}), "processos": len({p["processo"] for x in itens for p in x["processos"]}),
            "outros_servidores": len(outros), "cruzados": len(com), "sem_mes": len(sem_mes), "sem_folha": len(sem_folha - com),
            "folha_de": min(meses, default=None), "folha_ate": max(meses, default=None), "ressalva": RESSALVA}


def _distancia(meses: list[str], de: str, ate: str) -> int | None:
    """Meses entre a folha da empresa e as assinaturas: positivo = assinou depois de sair; negativo = antes de entrar; 0 = ao mesmo tempo."""
    if not meses:
        return None
    return max(0, _num(de) - _num(meses[-1])) or min(0, _num(ate) - _num(meses[0]))


def atesta_e_recebe(fonte: sqlite3.Connection, linhas: Iterable[tuple], assinam: list[tuple]) -> list[dict]:
    """Quem atesta o serviço ou autoriza o pagamento de uma empresa e está na relação de pessoal DELA, em qualquer ano e processo.

    `assinam` = (processo, cnpj_raiz, doc_id, nome, cargo, AAAA-MM-DD, papel). Se a folha do Estado tem a pessoa, o CPF da relação
    tem de ser o dela: o diretor carimba a escala, e o nome dele cai ao lado do CPF de um plantonista. Se a folha não tem, vale só
    o nome (`cpf_confere` falso) e só em guia de FGTS ou relação bancária, onde não há carimbo."""
    por: dict[str, dict[str, list]] = {}
    for proc, raiz, doc, nome, cargo, em, papel in assinam:
        por.setdefault(raiz, {}).setdefault(nome, []).append((em, proc, doc, cargo, papel))
    rx = {raiz: re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, nomes), key=len, reverse=True)) + r")\b") for raiz, nomes in por.items()}
    ach: dict[tuple[str, str], dict] = {}
    for proc, raiz, empresa, de, _ate, _pago, doc, cpf6, ctx, pc, mes in linhas:
        if raiz in rx:
            for nome in set(rx[raiz].findall(ctx)):
                x = ach.setdefault((raiz, nome), {"nome": nome, "cnpj_raiz": raiz, "empresa": empresa, "_v": {}})
                x["_v"].setdefault(cpf6, []).append((mes or de or "", pc, proc, doc))
    nomes = sorted({n for _, n in ach})
    dela: dict[str, set[str]] = {}
    for cpf, n in fonte.execute(f"SELECT DISTINCT cpf, nome FROM registros_folha WHERE fonte = ? AND nome IN ({','.join('?' * len(nomes))})",
                                (FONTE, *nomes)):
        dela.setdefault(n, set()).add(cpf[2:8])
    itens = []
    for (raiz, nome), x in ach.items():
        v = x.pop("_v")
        confere = nome in dela
        vinc = [y for c, ys in v.items() for y in ys if (c in dela[nome] if confere else y[1] == "lista")]
        if not vinc:
            continue
        ass, meses = sorted(por[raiz][nome]), sorted({y[0] for y in vinc if y[0]})
        itens.append({**x, "cpf_confere": confere, "cargo": ass[-1][3], "papeis": sorted({a[4] for a in ass}),
                      "empresas_que_assina": sum(nome in ns for ns in por.values()),      # quem assina para todas não escolheu esta
                      "assinaturas": len({a[1:3] for a in ass}), "assina_de": ass[0][0], "assina_ate": ass[-1][0], "meses": meses,
                      "distancia": _distancia(meses, ass[0][0], ass[-1][0]), "pecas": sorted({y[1] for y in vinc}),
                      "docs": sorted({(y[2], y[3]) for y in vinc})[:20], "docs_assina": sorted({a[1:3] for a in ass})[:20]})
    return sorted(itens, key=lambda x: (not x["cpf_confere"], abs(x["distancia"]) if x["distancia"] is not None else 999, -x["assinaturas"], x["nome"]))


def atesto_depois(fonte: sqlite3.Connection, assinam: list[tuple]) -> list[dict]:
    """Atesto assinado depois da ÚLTIMA ordem bancária à empresa: o dinheiro saiu antes de alguém declarar que o serviço foi prestado
    (Lei 4.320/1964, art. 63). Um item por documento; `outros_antes` = quantos já haviam assinado o MESMO papel antes do pagamento."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent import processo_da_ob as PO
    from compliance_agent.ob_processo import grafias_gravadas
    paga, div = ob_paga_sql(fonte), PO.divergencias(fonte)
    por: dict[tuple[str, str], dict[str, list]] = {}
    for proc, raiz, doc, nome, cargo, em, papel in assinam:
        if papel == "atestou":
            por.setdefault((proc, raiz), {}).setdefault(doc, []).append((em, nome, cargo))
    itens = []
    for (proc, raiz), docs in por.items():
        grafias = sorted(grafias_gravadas(fonte, [f"SEI-{proc}"]))
        obs = fonte.execute("SELECT substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2), numero_ob, valor, nome_credor, rowid "
                            f"FROM ob_orcamentaria_siafe WHERE {PO.onde(fonte, 'processo IN (' + ','.join('?' * len(grafias)) + ')', [proc])} AND substr(credor,1,8) = ? AND {paga}",
                            (*grafias, raiz)).fetchall()
        if not obs:                                      # sem a OB não se sabe: não é «em dia»
            continue
        ultima = max(obs)
        for doc, ass in docs.items():
            tarde = sorted(a for a in ass if a[0] > ultima[0])
            if tarde:
                itens.append({"processo": proc, "cnpj_raiz": raiz, "empresa": ultima[3], "doc_id": doc, "pago_em": ultima[0], "ob": ultima[1],
                              "pago": round(sum(o[2] for o in obs), 2), "dias": (date.fromisoformat(tarde[-1][0]) - date.fromisoformat(ultima[0])).days,
                              "quem": [{"nome": n, "cargo": c, "em": e} for e, n, c in tarde], "outros_antes": len(ass) - len(tarde),
                              "ligacao": div[ultima[4]].texto if ultima[4] in div else None})
    return sorted(itens, key=lambda x: (x["outros_antes"] > 0, -x["dias"], x["processo"]))


_SQL_ASSINAM = """SELECT t.processo, a.cnpj_raiz, t.doc_id, t.nome, t.cargo, to_char(t.em, 'YYYY-MM-DD'), t.papel
 FROM tac_atesto t JOIN tac_alvo a USING (processo)"""


# só vale o documento lido com a regra que procura a apuração; o resto conta como não lido
_SQL_LIDOS = """SELECT a.processo, a.cnpj_raiz, a.empresa, a.pago, count(l.doc_id) FILTER (WHERE l.regra >= 2)
 FROM tac_alvo a JOIN tac_lido l USING (processo) GROUP BY 1, 2, 3, 4"""
_SQL_PENDENTES = """SELECT d.processo, d.titulo FROM documentos d LEFT JOIN tac_lido l ON l.processo = d.processo AND l.doc_id = d.doc_id AND l.regra >= 2
 WHERE l.doc_id IS NULL AND d.processo IN (SELECT processo FROM tac_lido)"""


# 31/12/2026: «escala» ou «folha de ponto» escrito em qualquer ponto bastava para a peça contar como relação de pessoal; 1.333 das 2.238
# escalas e 109 das 534 folhas eram pesquisa de preços, com gente de contratos de outros órgãos. O título da peça decide.
_NAO_E_PESSOAL = """EXISTS (SELECT 1 FROM documentos d WHERE d.processo = p.processo AND d.doc_id = p.doc_id
 AND d.titulo ~* '^\\s*(anexo\\s+)?(pesquisa|cota[cç]|proposta|mapa (de|comparativ)|banco de pre[cç])')"""


def _apuracao(fonte: sqlite3.Connection, con) -> dict:
    from compliance_agent.tac_pago import cadeias, por_empresa
    return tac_apuracao.sem_apuracao(con.execute(_SQL_LIDOS).fetchall(), con.execute("SELECT processo, doc_id, estado, trecho FROM tac_apuracao").fetchall(),
                                     con.execute(_SQL_PENDENTES).fetchall(), cadeias(fonte, por_empresa(fonte)["pagos"]))


def _inss(fonte: sqlite3.Connection, con) -> dict:
    # DISTINCT: a mesma pessoa aparece em muitos dias da folha, e são 959 mil linhas em `tac_pessoa`
    return inss_socios.cruzar(
        fonte, inss_socios.alvos(fonte, con.execute("SELECT processo, cnpj_raiz, empresa, pago FROM tac_alvo WHERE processo IN "
                                                    "(SELECT processo FROM tac_socios)").fetchall()),
        con.execute("SELECT processo, doc_id, diz FROM tac_socios").fetchall(),
        con.execute("SELECT DISTINCT processo, '', cpf6, peca FROM tac_pessoa p WHERE peca IN ('folha', 'escala') AND processo IN "
                    f"(SELECT processo FROM tac_socios) AND NOT {_NAO_E_PESSOAL}").fetchall())


def ler_saida() -> dict | None:
    """O último cruzamento gravado, ou None (INDISPONÍVEL) se nunca rodou."""
    try:
        return json.loads(SAIDA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_SQL_CRUZAR = f"""SELECT a.processo, a.cnpj_raiz, a.empresa, a.de, a.ate, a.pago, p.doc_id, p.cpf6, p.contexto, p.peca, p.mes
 FROM tac_pessoa p JOIN tac_alvo a USING (processo) WHERE NOT {_NAO_E_PESSOAL} ORDER BY p.cpf6, a.processo, p.doc_id, p.mes"""


class Linhas:
    """As linhas de `_SQL_CRUZAR`, aos poucos e quantas vezes for preciso. 25/12/2026: 959 mil linhas numa lista só ocupavam o
    1 GB do job; o kernel o matou 11 vezes em um dia (rc=-15). O cursor WITH HOLD fica pronto no servidor sem deixar transação
    aberta: o banco é o mesmo da fila, e transação longa ali impede a limpeza."""

    def __init__(self, con):
        self.cur = con.cursor(name="tac_cruzar", withhold=True, scrollable=True)
        self.cur.execute(_SQL_CRUZAR)

    def __iter__(self):
        self.cur.scroll(0, mode="absolute")
        while lote := self.cur.fetchmany(5000):          # iterar o cursor uma segunda vez devolve vazio, sem erro
            yield from lote


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("passo", choices=("alvos", "ler", "cruzar"))
    ap.add_argument("--prazo-s", type=float, default=1500)
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import arvore as A
    con = A.conectar()
    try:
        if a.passo == "ler":
            r = ler(con, a.prazo_s)
        else:
            fonte = sqlite3.connect(f"file:{_REPO / 'data' / 'compliance.db'}?mode=ro", uri=True)
            try:
                if a.passo == "alvos":
                    r = {"alvos": gravar_alvos(con, alvos(fonte))}
                else:
                    linhas = Linhas(con)
                    j = cruzar(fonte, linhas)
                    assinam = con.execute(_SQL_ASSINAM).fetchall()
                    j["atesta_e_recebe"] = atesta_e_recebe(fonte, linhas, assinam)
                    j["atesto_depois"] = atesto_depois(fonte, assinam)
                    j["atesto_sem_cargo"] = atesto_sem_cargo(fonte, con.execute(
                        "SELECT t.processo, a.cnpj_raiz, a.empresa, a.ate, a.pago, t.doc_id, t.nome, t.cargo, to_char(t.em, 'YYYY-MM-DD') "
                        "FROM tac_atesto t JOIN tac_alvo a USING (processo) WHERE t.papel = 'atestou'").fetchall())
                    j["diretor_socio"] = diretor_socio(fonte, con.execute("SELECT processo, cnpj_raiz, empresa, de, ate, pago FROM tac_alvo").fetchall())
                    j["diretor_na_escala"] = diretor_na_escala(fonte, con.execute(
                        "SELECT a.processo, a.cnpj_raiz, a.empresa, a.de, a.pago, h.doc_id, h.nome, h.vezes FROM tac_horario h JOIN tac_alvo a USING (processo)").fetchall())
                    ap = _apuracao(fonte, con)
                    j["sem_apuracao"], j["apuracao"] = ap.pop("itens"), ap
                    ns = _inss(fonte, con)
                    j["inss_socios"], j["inss"] = ns.pop("itens"), ns
                    j["com_atesto"] = len({a[0] for a in assinam if a[6] == "atestou"})
                    j["lidos"] = con.execute("SELECT count(*) FROM tac_lido").fetchone()[0]
                    j["em"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    tmp = SAIDA.with_suffix(".tmp")
                    tmp.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, SAIDA)
                    listas = ("atesta_e_recebe", "atesto_depois", "atesto_sem_cargo", "diretor_socio", "diretor_na_escala", "sem_apuracao",
                              "inss_socios")
                    r = {k: v for k, v in j.items() if k not in ("itens", "ressalva", *listas)} | {
                        k: len(j[k]) for k in listas}
            finally:
                fonte.close()
    finally:
        con.close()
    print("pessoas_tac:", json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
