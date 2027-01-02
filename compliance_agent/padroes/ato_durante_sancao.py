# -*- coding: utf-8 -*-
"""Contrato, prorrogação ou acréscimo assinado com a empresa sob sanção em vigor, e a consulta a CEIS e CNEP que os autos não mostram.

ORIGEM: SEI-220005/000060/2026 (Jucerja, Sistematech): o 2º termo aditivo ao Contrato 015/2024 (144268715), R$ 2.830.187,02, prorroga por 12 meses e foi assinado em 05/10/2026, dentro
da inidoneidade declarada pelo TCU (26/11/2025 a 26/11/2026, TC 006.195/2019-9). E SEI-030002/000550/2025 (Degase): o 4º termo (91411098), de 29/07/2024, passa o contrato da B7,
impedida pelo TCE-RJ desde 06/05/2024, para a MANUTEC por cisão parcial.

SINAL: a data do ato cai dentro da sanção. O alcance é o da régua da casa (`sancao_abrangencia`): inidoneidade da Lei 8.666 ou da 14.133 alcança todos; impedimento, só o ente que aplicou;
suspensão, só o órgão; a inidoneidade do TCU (Lei 8.443, art. 46) só fecha a licitação federal.
Forte: alcança o Estado, é contrato, prorrogação ou acréscimo lido nos autos, e nenhum documento lido mostra consulta. Médio: alcança, mas a prova é só a da base ou a consulta está INDISPONÍVEL;
inidoneidade de alcance menor sem consulta; ou contrato de sancionada passado a outra empresa. Fraco: a consulta está nos autos; a sanção foi publicada depois do ato; a improbidade não diz o ente lesado (Lei 8.429, art. 12, §4º); ou o SIGA-RJ só dá a data do registro.

FORA: rescisão, apostila, supressão e só reajuste (não renovam o vínculo); impedimento de outro ente e suspensão de outro órgão; «Decorrido» do SIGA-RJ, que não diz a data final; TAC;
registro cancelado; cópia de contrato de outro ano, cuja assinatura eletrônica é a de quem juntou.

LIMITES: o termo sem CNPJ no cabeçalho não é lido. A CGU retira do cadastro a sanção vencida: antes de 01/2027 só existem as de `sancoes_vencidas` do yaml desta regra.
INOCENTES: consulta guardada no processo da contratação; decisão judicial que suspendeu a sanção; serviço essencial sem substituto; reorganização societária real.
Norma: Lei 14.133/2021, art. 91, §4º (consultar Ceis e Cnep antes de formalizar ou prorrogar, e juntar ao processo), art. 156, §§4º e 5º, e art. 137, III; Lei 8.666/1993, arts. 55, XIII, e 87.
"""
from __future__ import annotations

import re
from collections import defaultdict
from functools import lru_cache

import yaml

from compliance_agent import sancao_abrangencia as S
from compliance_agent.knowledge.efeito_sancao import AMPLO, efeito
from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes._comum import con_ro

ID = "ato_durante_sancao"
CAMPOS = "cadastro, categoria, data_inicio, data_fim, orgao, uf, fundamentacao, processo"
_CNPJ = re.compile(r"(?<!\d)(\d{2})\.?(\d{3})\.?(\d{3})\s?/\s?(\d{4})\s?-?\s?(\d{2})(?!\d)")
_TIT_CONTRATO = re.compile(r"^\s*(?:anexo\s+|c[óo]pia\s+(?:do\s+)?)?(?:(?:termo\s+de\s+)?contrato|ctt)\b", re.I)
_TIT_NAO = re.compile(r"minuta|publica|extrato|saldo|consulta|fisca|gest[ãa]o|gestor|rescis|social|parecer|despacho|cancelamento|refer[êe]ncia|designa|rela[çc][ãa]o", re.I)
_FORA = re.compile(r"rescis[ãa]o\s+(?:amig|unilat|contrat|do\s+contrato\s+n)|distrato|apostilamento|supress[ãa]o", re.I)
_SUCESSAO = re.compile(r"cis[ãa]o\s+(?:parcial|total|empresarial|da\s+empresa)|sub-?\s?roga[çc][ãa]o|altera[çc][ãa]o\s+(?:de|da)\s+pessoa\s+jur[íi]dica|incorpora[çc][ãa]o\s+(?:da|pela)\s+(?:empresa|sociedade)|cess[ãa]o\s+do\s+contrato", re.I)
_PRORROGA = re.compile(r"prorroga", re.I)
_ACRESCE = re.compile(r"acr[ée]scimo", re.I)
_FECHO = re.compile(r"Rio\s+de\s+Janeiro\s*,\s*(\d{1,2}\s+de\s+[a-zç]+\s+de\s+\d{4})", re.I)
_EXTRATO = re.compile(rf"data\s+d[ae]\s+a\s?s\s?s\s?i\s?n\s?a\s?t\s?u\s?r\s?a\s*:?\s*({C.DATA_PADRAO})", re.I)
_CONSULTA = re.compile(r"\bCEIS\b|\bCNEP\b|empresas\s+inid[ôo]neas|licitantes\s+inid[ôo]neos|inid[ôo]neos\s+e\s+suspens|consulta\s+consolidada\s+de\s+pessoa\s+jur|certid[ãa]o\s+negativa\s+(?:correcional|de\s+inidoneidade)", re.I)
_TIT_INSTRUMENTO = re.compile(r"contrato|\bCTT?\b|aditivo|edital|minuta|termo\s+de\s+refer|projeto\s+b|ata\s+de\s+registro|publica", re.I)   # a cláusula de penalidade cita o CEIS sem que ninguém o tenha consultado


@lru_cache(maxsize=1)
def _semente() -> list[dict]:
    """Sanções que a CGU já tirou do cadastro e que a casa provou no original."""
    return yaml.safe_load((C.RAIZ / "config" / "padroes" / f"{ID}.yaml").read_text(encoding="utf-8")).get("sancoes_vencidas") or []


def cnpjs(texto: str) -> list[str]:
    return list(dict.fromkeys("".join(m.groups()) for m in _CNPJ.finditer(texto)))


def tipo_do_ato(texto: str, aditivo: bool) -> str | None:
    """contrato | prorrogação | acréscimo | sucessão; None = ato que não renova nem amplia o vínculo (rescisão, apostila, supressão, só reajuste)."""
    cab = texto[:6000]
    if aditivo and _SUCESSAO.search(cab):
        return "sucessão"
    if not aditivo:
        return "contrato"
    return "prorrogação" if _PRORROGA.search(cab) else None if _FORA.search(cab) else "acréscimo" if _ACRESCE.search(cab) else None


def data_do_ato(texto: str) -> str | None:
    """A data do fecho («Rio de Janeiro, 30 de julho de 2024»); sem ela, a primeira assinatura eletrônica. A cópia juntada depois traz a assinatura de quem juntou."""
    ds = [d for m in _FECHO.finditer(texto) if (d := C.data_br(m.group(1)))]
    return min(ds) if ds else C.data_assinatura_apos(texto, 0, len(texto))


def _data_do_extrato(docs: list[dict], num: str) -> str | None:
    """A data da assinatura no extrato do Diário que traz o número do contrato: o contrato escaneado vem com a data à mão."""
    for d in docs:
        if re.search(r"extrato|publica|d\.?\s?o\.?e?\b|ioerj|di[áa]rio", d.get("titulo") or "", re.I):
            t = C.ler(d)
            for m in _EXTRATO.finditer(t):
                n = [C.norm_contrato(x.group(1)) for x in C.RE_CONTRATO_NO.finditer(t, max(0, m.start() - 2500), m.start())]
                if n and n[-1] == num:
                    return C.data_br(m.group(1))
    return None


def _da_siga(enq: str, data: str, orgao: str, status: str) -> dict | None:
    """Sanção do SIGA-RJ no formato do CEIS. «Decorrido» não diz quando acabou: não se afirma nada com ela."""
    if status != "Vigente" or not (d := C.data_br(data)):
        return None
    return {"cadastro": "SIGA-RJ", "categoria": enq, "fundamentacao": re.sub(r"\bInc\.\s*", "", enq), "data_inicio": d, "data_fim": None, "orgao": orgao, "uf": "RJ",
            "esfera_sancionador": None if S.ente_do_orgao(orgao, "RJ")["esfera"] == "federal" else "ESTADUAL", "processo": None}


def sancoes(con) -> dict[str, list[dict]]:
    """{raiz do CNPJ: sanções}: CEIS/CNEP de hoje, as que já saíram do cadastro (`sancoes_federais_vencidas`) e as vigentes do SIGA-RJ."""
    out = defaultdict(list)
    for s in _semente():
        out[s["cpf_cnpj"][:8]].append({**dict.fromkeys(S.CAMPOS_CEIS), **s})
    tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t in ("sancoes_federais", "sancoes_federais_vencidas"):
        if t not in tabelas:
            continue
        for r in con.execute(f"SELECT cpf_cnpj, {CAMPOS}, {S.sql_campos_ceis(con)} FROM {t} WHERE length(cpf_cnpj)=14"):
            out[r[0][:8]].append(dict(zip((*CAMPOS.split(", "), *S.CAMPOS_CEIS), r[1:])))
    if "siga_sancoes" in tabelas:
        for doc, *r in con.execute("SELECT doc, enquadramento, data_efetivacao, orgao_apenador, status FROM siga_sancoes WHERE length(doc)=14"):
            if s := _da_siga(*r):
                out[doc[:8]].append(s)
    return out


def alcance(lista: list[dict], data: str) -> tuple[str, dict] | None:
    """A sanção que mais pesa na data do ato: ('alcança', s) veda contratar com o Estado; ('inidônea', s) é inidoneidade de alcance menor (TCU: só licitação federal).
    None = nada vigente, ou impedimento de outro ente e suspensão de outro órgão, que não alcançam o Estado. Função pura."""
    menor = None
    for s in lista:
        if not S.vigente_em(s, data):
            continue
        do_tcu = "tribunal de contas da uniao" in C.sem_acento(s["orgao"] or "").lower()      # só licitação federal, ainda que o cadastro cite o art. 87 da Lei 8.666
        if not do_tcu and S.veda_comprador_rj(s, "estado")["veda"]:
            return "alcança", s
        if efeito(s["categoria"])["efeito"] == AMPLO and "inidoneidade" in C.sem_acento(s["categoria"]).lower() and not menor:
            menor = ("inidônea", s)
    return menor


def grau(que: str, tipo: str, consulta: bool | None, dos_autos: bool = True, data_incerta: bool = False) -> str:
    """`consulta`: True = os autos mostram consulta a sanções; False = lidos, e não mostram; None = autos fora deste acervo.
    `data_incerta`: a sanção só foi publicada depois do ato, ou o SIGA-RJ dá a data do registro e não a da assinatura."""
    if consulta or data_incerta or tipo == "sucessão" and que != "alcança":
        return "fraco"
    return "forte" if que == "alcança" and tipo != "sucessão" and dos_autos and consulta is False else "medio"


def _so_antes(texto: str, desde: str) -> bool:
    """Todas as datas do documento são de antes da sanção: a consulta da licitação não vale para o ato de anos depois."""
    ds = [d for m in re.finditer(C.DATA_PADRAO, texto) if (d := C.data_br(m.group(0)))]
    return bool(ds) and max(ds) < desde


def consulta_nos_autos(docs: list[dict], desde: str = "", raiz: str = "") -> tuple[bool | None, str | None, int]:
    """(houve?, documento, quantos lidos). Contrato, edital e minuta ficam de fora: citam o CEIS na cláusula de penalidade. `desde` = início da sanção;
    `raiz` = 8 dígitos do CNPJ: consulta que só traz o CNPJ de outra licitante não conta."""
    lidos = 0
    for d in docs:
        if d.get("alheio"):
            continue
        t = C.ler(d, 60000) if d.get("caminho") else ""
        lidos += bool(t)
        if _so_antes(t, desde) or raiz and (cs := cnpjs(t)) and raiz not in {c[:8] for c in cs}:
            continue
        if re.search(r"\bCEIS\b|\bCNEP\b|inid[ôo]ne", d.get("titulo") or "", re.I):
            return True, d["titulo"], lidos
        if t and not _TIT_INSTRUMENTO.search(d.get("titulo") or "") and _CONSULTA.search(t):
            return True, d["titulo"], lidos
    return (False if lidos else None), None, lidos


def pagina_do_diario(texto: str) -> bool:
    """Página do Diário Oficial guardada como «Termo Aditivo»: atos de muitas empresas, cada um fechado por «Id: NNNNNNN». Não prova ato deste processo.
    02/01/2027: a sanção da Cruz Vermelha, citada num aviso da mesma página, caía sobre a Agile e a Kitfire. Função pura."""
    return (len(re.findall(r"\bId:\s*\d{6,8}\b", texto)) >= 2
            or bool(re.search(r"\bANO\s+[LXVI]+[-.\s]{1,4}N[.º°o\s]{1,4}\d{1,3}.{0,12}PARTE", texto[:1500])))      # o OCR come o «Id:», o cabeçalho fica


def atos_dos_autos(docs: list[dict], sanc: dict[str, list[dict]]) -> list[dict]:
    """Contratos e termos aditivos do processo com empresa que tem sanção no cadastro: [{tipo, data, cnpj, outros, que, sancao, doc, trecho}]."""
    out = {}
    for d in docs:
        ad = C.eh_termo_aditivo(d)
        tit = d.get("titulo") or ""
        if d.get("alheio") or not (ad or _TIT_CONTRATO.search(tit) and not _TIT_NAO.search(tit)):
            continue
        t = C.sem_rodape(C.ler(d))
        if pagina_do_diario(t):
            continue
        cab = t[:6000]
        achou = [c for c in cnpjs(cab) if c[:8] in sanc]
        if not achou or not (tipo := tipo_do_ato(t, ad)):
            continue
        num = C.RE_CONTRATO_NO.search(tit + "\n" + cab)
        num = C.norm_contrato(num.group(1)) if num else None
        data = data_do_ato(t) or (_data_do_extrato(docs, num) if num and not ad else None)
        if not data:
            continue
        if not ad and num and num[-4:] != data[:4]:       # contrato de outro ano: a data é a de quem juntou a cópia
            continue
        for c in achou:
            if r := alcance(sanc[c[:8]], data):
                out.setdefault((c[:8], tipo, data), {"tipo": tipo, "data": data, "cnpj": c, "contrato": num, "que": r[0], "sancao": r[1], "doc": d["i"], "titulo": tit})
    return list(out.values())


def _frase_sancao(s: dict) -> str:
    return (f"{s['cadastro']}: {s['categoria']}, {s['orgao']}, de {s['data_inicio']} a {s['data_fim'] or 'sem data final no cadastro'}"
            + (f", processo {s['processo']}" if s.get("processo") else ""))


def _porque(tipo: str, que: str) -> str:
    if tipo == "sucessão":
        return ("o contrato de empresa sancionada passou para outra por cisão, cessão ou sub-rogação, com a sanção em vigor. São pessoas jurídicas diferentes, e a sanção de uma não alcança a outra por si só; "
                "o que se confere é se a troca serviu para contornar a sanção (sócios, administrador e acervo em comum) e se a sucessora comprovou a habilitação. Inocente: reorganização societária real, aceita pelo TCU")
    base = ("a Administração tem de consultar CEIS e CNEP e juntar o resultado antes de contratar e antes de prorrogar. Contrato em curso não cai sozinho com a sanção, mas contrato novo, prorrogação e acréscimo são atos novos. ")
    return base + ("Inocentes não excluídas: consulta guardada no processo da contratação, decisão judicial que suspendeu a sanção, serviço essencial sem substituto." if que == "alcança" else
                   "Esta inidoneidade vale para licitação federal ou com verba da União: não proíbe o ato do Estado. O ponto é contratar sem registrar que se sabia da fraude. Inocentes não excluídas: recurso próprio do Estado, consulta guardada noutro processo.")


def _pagos(con, cnpj: str | None, proc: str, desde: str) -> tuple[float, int]:
    """(R$, quantas OBs) pagas no processo desde o ato; `cnpj` None = a qualquer credor (a sucessora não tem o CNPJ da sancionada)."""
    from compliance_agent.padroes._pagamento_comum import data_br, obs_pagas
    obs = [o for o in obs_pagas(con, [f"SEI-{proc}"]).get(f"SEI-{proc}", []) if (not cnpj or (o["credor"] or "")[:8] == cnpj[:8]) and (d := data_br(o["data_emissao"])) and d.isoformat() >= desde]
    return round(sum(float(o["valor"] or 0) for o in obs), 2), len(obs)


def _pago_na_sancao(con, s: dict, cnpj: str) -> float:
    """R$ por OB paga à empresa (todos os estabelecimentos, todos os processos do Estado) enquanto a sanção vigorava."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    dia = "substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)"
    return round(con.execute(f"SELECT COALESCE(SUM(valor),0) FROM ob_orcamentaria_siafe WHERE credor>=? AND credor<? AND length(credor)=14 AND {_ob_paga(con)} AND {dia} BETWEEN ? AND ?",
                             (cnpj[:8], cnpj[:8] + "a", s["data_inicio"], s["data_fim"] or "9999")).fetchone()[0], 2)


def _do_siga(con, sanc: dict) -> list[dict]:
    """Contratos novos do SIGA-RJ com empresa sancionada na data. TAC e registro cancelado ficam de fora."""
    tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out = []
    if "contratos_siga" not in tabelas:
        return out
    for num, proc, cnpj, data, valor, tipo, orgao, assinado in con.execute(
            "SELECT contratacao, processo, cnpj, COALESCE(data_assinatura, data_contratacao), valor_contrato, tipo_aquisicao, unidade, data_assinatura FROM contratos_siga WHERE length(cnpj)=14 AND COALESCE(status,'') NOT LIKE 'Cancel%'"):
        chave = C.chave_processo(proc)
        if cnpj[:8] not in sanc or not chave or re.search(r"ajuste de contas|\bTAC\b", tipo or "", re.I):
            continue
        if r := alcance(sanc[cnpj[:8]], (data or "")[:10]):
            out.append({"processo": chave, "tipo": "contrato", "data": data[:10], "cnpj": cnpj, "contrato": num, "que": r[0], "sancao": r[1], "doc": None, "titulo": f"contratação {num} do SIGA-RJ", "valor": valor, "modalidade": tipo, "orgao": orgao, "assinado": bool(assinado)})
    return out


def _processos_de_sancionadas(con, sanc: dict, siga: list[dict]) -> set[str]:
    """Pastas dos processos com OB ou contrato do SIGA-RJ de empresa com sanção. Neles se leem todos os documentos; nos outros, só a família dos aditivos (o índice)."""
    out = {C.tag_de(a["processo"]) for a in siga}
    # ob-qualquer-status: só escolhe a pasta que se vai ler; o valor pago sai de outra consulta, com o filtro
    for p, cred in con.execute("SELECT DISTINCT processo, credor FROM ob_orcamentaria_siafe WHERE length(credor)=14 AND processo LIKE '%/%/%'"):
        if cred[:8] in sanc and (k := C.chave_processo(p)):
            out.add(C.tag_de(k))
    return out


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = con_ro()
    try:
        sanc = sancoes(con)
        do_siga = [] if limite else _do_siga(con, sanc)
        if so is not None:
            idx = {t: {"docs": C.documentos(t)[0]} for t in so}
        else:
            idx = dict(C.indice(limite=limite)["processos"])
            if not limite:
                idx |= {t: {"docs": ds} for t in _processos_de_sancionadas(con, sanc, do_siga) if (ds := C.documentos(t)[0])}
        funil = {"processos": len(idx), "empresas_com_sancao": len(sanc), "atos_nos_autos": 0, "contratos_do_siga": 0}
        atos = [{**a, "processo": C.chave_de_tag(t)} for t, p in idx.items() for a in atos_dos_autos(p["docs"], sanc)]
        funil["atos_nos_autos"] = len(atos)
        vistos = {(a["processo"], a["cnpj"][:8]) for a in atos}
        siga = [a for a in do_siga if (a["processo"], a["cnpj"][:8]) not in vistos and (so is None or C.tag_de(a["processo"]) in so)]
        funil["contratos_do_siga"] = len(siga)
        achados, autos = [], {}
        for a in atos + siga:
            p, desde = a["processo"], a["sancao"]["data_inicio"]
            k = (p, desde, "" if a["tipo"] == "sucessão" else a["cnpj"][:8])
            if k not in autos:
                autos[k] = consulta_nos_autos(C.documentos(C.tag_de(p))[0], *k[1:])
            houve, onde, lidos = autos[k]
            pago, n = _pagos(con, None if a["tipo"] == "sucessão" else a["cnpj"], p, a["data"])
            publicada = (a["sancao"].get("data_publicacao") or "")[:10]
            tarde = publicada > a["data"]
            lesado = "8429" in (a["sancao"].get("fundamentacao") or "") and desde >= "2021-10-26"
            fonte = f"doc {a['doc']} ({a['titulo'][:70]})" if a["doc"] is not None else a["titulo"]
            achados.append(C.achado(
                p, grau(a["que"], a["tipo"], houve, a["doc"] is not None, tarde or lesado or not a.get("assinado", True)),
                prova=(f"{a['tipo']} de {a['data']}{', contrato ' + a['contrato'] if a['contrato'] and a['doc'] is not None else ''} — {fonte}; {_frase_sancao(a['sancao'])}; "
                       + (f"os autos citam consulta a sanções ({onde})" if houve else f"{lidos} documentos lidos, nenhum mostra consulta a CEIS, CNEP ou à sanção" if houve is False else "consulta a sanções INDISPONÍVEL: autos fora deste acervo")
                       + (f"; a sanção só foi publicada em {publicada}, depois do ato" if tarde else "")
                       + ("; improbidade depois da Lei 14.230/2021 só fecha, em regra, o ente lesado, que o cadastro não diz" if lesado else "") + ("" if a.get("assinado", True) else "; a data é a do registro no SIGA-RJ, não a da assinatura")),
                porque=_porque(a["tipo"], a["que"]), fonte=("autos (SEI)" if a["doc"] is not None else "SIGA-RJ") + " × CEIS/CNEP e SIGA-RJ sanções × SIAFE",
                tipo_do_ato=a["tipo"], data_do_ato=a["data"], alcanca_o_estado=a["que"] == "alcança", fornecedor_cnpj=a["cnpj"], consulta_a_sancoes=houve,
                valor_contratado=a.get("valor"), pago_desde_o_ato=pago if n else None, obs_desde_o_ato=n,
                pago_a_empresa_durante_a_sancao=_pago_na_sancao(con, a["sancao"], a["cnpj"])))
    finally:
        con.close()
    cob = {"processos_sem_autos_aqui": sum(1 for v in autos.values() if v[0] is None),
           "nota": "a CGU retira do cadastro a sanção vencida; antes de 01/2027 a base não a guardava. «Decorrido» do SIGA-RJ não traz a data final: não conta"}
    return C.resultado(ID, len(idx), cob, achados, funil)
