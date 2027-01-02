# -*- coding: utf-8 -*-
"""Aditivo de 20% ou mais do contrato assinado no primeiro ano.

ORIGEM: as pavimentações da Secretaria das Cidades. Contrato 036/2025 (Nova Oriente, lote 8), assinado em 15/10/2025 e acrescido em 47,554%, R$ 35.599.432,94, em 16/12/2025: 62 dias
(SEI-510001/000907/2026, docs 139448921 e 139450305). `acrescimo_colado_no_teto` mede o tamanho do aditivo; aqui o que conta é ele vir cedo.

SINAL: a soma dos acréscimos declarados nos termos assinados até 365 dias depois do contrato chega a 20% do valor inicial.
  forte = em até 180 dias, ou acima de 25%; medio = de 20% a 25% no resto do primeiro ano.
FORA (por código): reajuste e repactuação; termo sem data; contrato cuja data não se lê no próprio contrato, no extrato dele ou no termo (portaria não serve); data de outro ano que o do número.
Lê também o que só a esteira tem (data/sei_texto), pelo cabeçalho do papel, porque lá não há título.
MEDIÇÃO (02/01/2027), nos 19.355 processos da VM-1: antes, 0. 1.386 têm termo aditivo, 164 somam 20% ou mais, 122 com data do contrato. A primeira versão acendia 50 processos de 20 contratos; abertos no
original, 2 contratos eram falsos (despacho lido como termo, portaria lida como contrato) e a regra foi corrigida. Com a correção, conferida nos 109 processos candidatos, acendem 47 processos de 18
contratos: 32 fortes e 15 médios. Abertos no original 7 dos 18, os 7 certos. O caso de origem acende.
LIMITES: 2.000 termos aditivos sem texto; os outros contratos da mesma secretaria não têm o termo na VM-1. Cada processo de pagamento do contrato acende: contar contratos, não processos.
INOCENTES NÃO EXCLUÍDAS: reforma de edifício, cujo teto é 50% (as três da FAETEC com a Scalle); fato posterior e provado; acréscimo qualitativo justificado. Até 25% o aditivo é permitido: o indício é de
planejamento falho ou de licitação a menor, não de ilegalidade do percentual.
Norma: Lei 8.666/1993 art. 65, §1º; Lei 14.133/2021 arts. 124 a 126.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import date
from pathlib import Path

from compliance_agent import limites_aditivo as L
from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes import _pagamento_comum as P

ID = "aditivo_grande_no_primeiro_ano"
MIN_PCT, CEDO, ANO = 20.0, 180, 365
_TIT = re.compile(r"contrato|aditivo", re.I)
_TIT_FORA = re.compile(r"minuta|portaria|consulta|comiss[ãa]o|registro|parecer|despacho|e-?mail|of[íi]cio|edital|proposta", re.I)
_CAB_TERMO = re.compile(r"TERMO\s+(?:DE\s+)?ADITIVO\b.{0,160}\bCONTRATO\b.{0,200}\b(?:ENTRE SI|CELEBRA)", re.I)
_CAB_CONTRATO = re.compile(r"\bCONTRATO\b.{0,30}[Nn][.º°oO]*\s*\d{1,4}/20\d\d")
_NUM_SEI = re.compile(r"\((\d{6,})\)\s*$")
TEXTO = C.RAIZ / "data" / "sei_texto"
_OUTRO_ATO = re.compile(r"I\s*N\s*S\s*T\s*R\s*U\s*M\s*E\s*N\s*T\s*O\s*:|\bId:\s*\d")
_EXTRATO = re.compile(r"D\s*A\s*T\s*A\s+D\s*[AE]\s+A\s*S\s*S\s*I\s*N\s*A\s*T\s*U\s*R\s*A\s*:?\s*(\d{2}/\d{2}/\d{4})", re.I)
_DO_TERMO = r"contrato\s*(?:\w{{3,12}}\s+(?=n))?(?:n[º°o.]*\s*)?0*{num}\s*/\s*(?:20)?{ano}[^.;]{{0,60}}?(?:assinado|celebrado|firmado)\s+em\s+({data})"


def assinatura_do_contrato(docs: list[tuple[str, str]], contrato: str) -> tuple[date, str] | None:
    """(data, título do papel) da assinatura do contrato `n/aaaa`. Vale, nesta ordem: a assinatura eletrônica, a data ao pé e o extrato do papel que é o contrato; por último, a data que o termo cita.
    Data de outro ano que o do número não serve. Função pura."""
    num, ano = contrato.split("/")
    cita = re.compile(_DO_TERMO.format(num=num, ano=ano[2:], data=C.DATA_PADRAO), re.I)
    docs = [(tit, t) for tit, t in docs if not _TIT_FORA.search(tit)]
    proprios = [(tit, t) for tit, t in docs if not re.search(r"aditivo|apostil|\bTA\b", tit, re.I) and contrato in {C.norm_contrato(x) for x in C.RE_CONTRATO_NO.findall(f"{tit} {t[:1500]}")}]
    paginas = [(tit, t) for tit, t in proprios if re.search(r"publica|extrato|di[áa]rio|\bD\.?O\b", tit, re.I)]           # a página do Diário traz atos alheios
    proprios = [x for x in proprios if x not in paginas]
    numero = re.compile(rf"(?<!\d)0*{num}\s*/\s*(?:20)?{ano[2:]}(?!\d)")
    for papeis, datas in ((proprios, lambda t: [C.data_assinatura_apos(t, 0, len(t))]), (proprios, lambda t: [str(P.data_ymd(m[3], P.mes_num(m[2]), m[1])) for m in P._RE_DATA_LOCAL.finditer(t)]),
                          (paginas + proprios, lambda t: [C.data_br(m[1]) for m in _EXTRATO.finditer(_OUTRO_ATO.split(t[n.end():], maxsplit=1)[0])][:1] if (n := numero.search(t)) else []), (docs, lambda t: [C.data_br(m[1]) for m in cita.finditer(t)])):
        for tit, t in papeis:
            if d := next((d for d in datas(t) if d and d[:4] == ano), None):
                return date.fromisoformat(d), tit
    return None


def julgar(decls: list[dict], contrato_em: date) -> dict | None:
    """{grau, pct, dias, itens}: a soma dos acréscimos assinados no primeiro ano do contrato. Função pura."""
    itens = [x for x in decls if x.get("data") and 0 <= (date.fromisoformat(x["data"]) - contrato_em).days <= ANO and not C.RE_REAJUSTE.search(x.get("trecho") or "")]
    pct = round(sum(x["pct"] for x in itens), 2)
    if pct < MIN_PCT:
        return None
    dias = max((date.fromisoformat(x["data"]) - contrato_em).days for x in itens)
    return {"grau": "forte" if dias <= CEDO or pct > 25 else "medio", "pct": pct, "dias": dias, "itens": itens}


def do_processo(termos: list[tuple[dict, str]], papeis: list[tuple[str, str]], funil: dict | None = None) -> tuple | None:
    """(contrato, (data, papel), julgamento) do contrato mais grave do processo. Função pura."""
    funil = funil if funil is not None else {}
    decl = {c: ds for c, ds in C.declaracoes_do_processo(termos).items() if c != "?" and sum(x["pct"] for x in ds) >= MIN_PCT}
    if not decl:
        return None
    funil["com_acrescimo_de_20"] = funil.get("com_acrescimo_de_20", 0) + 1
    papeis = papeis + [(d["titulo"], t) for d, t in termos]
    datas = {c: a for c in decl if (a := assinatura_do_contrato(papeis, c))}
    funil["com_data_do_contrato"] = funil.get("com_data_do_contrato", 0) + bool(datas)
    js = [(c, a, j) for c, a in datas.items() if (j := julgar(decl[c], a[0]))]
    return max(js, key=lambda x: (x[2]["grau"] == "forte", x[2]["pct"])) if js else None


def da_esteira(raiz: Path | None = None) -> dict[str, tuple[list, list]]:
    """{tag: (termos, papéis)} do que só a esteira leu (data/sei_texto): o papel se reconhece pelo cabeçalho, porque lá não há título."""
    raiz = raiz or TEXTO
    if not raiz.is_dir():
        return {}
    r = subprocess.run(["nice", "-n", "19", "grep", "-rlaiE", "--include=*.e4.json", r"valor inicial (atualizado )?d[oe]", str(raiz)], capture_output=True, text=True, check=False)
    out = {}
    for pasta in sorted({Path(x).parent for x in r.stdout.splitlines()}):
        termos, papeis = [], []
        for p in sorted(pasta.glob("sei_*.e4.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            t = "\n".join(str(pg.get("texto") or "") for pg in d.get("paginas") or [])
            num, alto = str(d.get("doc_id") or p.name).removeprefix("sei:"), re.sub(r"\s+", " ", t[:700])
            m = _CAB_TERMO.search(alto)
            if re.search(r"despacho|parecer|of[íi]cio|minuta|ap[óo]lice|nota t[ée]cnica|publica|di[áa]rio oficial", alto[:m.start()] if m else alto[:120], re.I):
                continue
            if m:
                termos.append(({"i": num, "titulo": f"Termo Aditivo ({num})", "fonte": "sei_texto"}, t))
            elif _CAB_CONTRATO.search(alto):
                papeis.append((f"Contrato ({num})", t))
        if termos:
            out[pasta.name] = (termos, papeis)
    return out


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    esteira = {} if limite else da_esteira()
    funil = {"processos": len(set(idx) | set(esteira)), "com_termo_aditivo": 0, "com_acrescimo_de_20": 0, "com_data_do_contrato": 0, "achados": 0}
    cob = {"termos_sem_texto": 0, "termos_alheios": 0, "processos_so_da_esteira": len(set(esteira) - set(idx))}
    achados = []
    for tag in sorted(set(idx) | set(esteira)):
        p = idx.get(tag) or {"docs": []}
        termos, fora = C.termos_do_processo(p)
        papeis = [(d["titulo"], C.ler(d)) for d in p["docs"] if not d.get("alheio") and _TIT.search(d["titulo"] or "")] if termos or tag in esteira else []
        do_lado = esteira.get(tag, ([], []))
        ja = {m[1] for d, _ in termos if (m := _NUM_SEI.search(d["titulo"] or ""))}
        termos = termos + [x for x in do_lado[0] if x[0]["i"] not in ja]
        cob["termos_sem_texto"] += fora["sem_texto"]
        cob["termos_alheios"] += fora["alheios"]
        if not termos:
            continue
        funil["com_termo_aditivo"] += 1
        if not (pior := do_processo(termos, papeis + do_lado[1], funil)):
            continue
        funil["achados"] += 1
        c, (em, papel), j = pior
        prova = f"contrato {c} assinado em {em:%d/%m/%Y} ({papel}); " + "; ".join(
            f"doc {x['doc']}: +{str(x['pct']).replace('.', ',')}%, assinado em {date.fromisoformat(x['data']):%d/%m/%Y}, «{x['trecho'][:220]}»" for x in j["itens"][:4])
        achados.append(C.achado(C.chave_de_tag(tag), j["grau"], prova=prova, porque=(
            f"acréscimo de {P.fmt(j['pct'])}% do contrato em {j['dias']} dias. Necessidade que aparece tão cedo já existia na licitação: o valor licitado estava a menor, ou o contrato foi aumentado "
            "sem nova disputa. Inocentes não excluídas: fato posterior e provado; acréscimo qualitativo justificado; reforma de edifício, cujo teto é 50%. Pedir a justificativa técnica e o parecer. "
            f"Norma: {L.ato_normativo('8666')} / {L.ato_normativo('14133')}."), fonte="contrato e termos aditivos do processo", contrato=c, pct=j["pct"], dias=j["dias"]))
    return C.resultado(ID, funil["com_acrescimo_de_20"], cob, achados, funil)
