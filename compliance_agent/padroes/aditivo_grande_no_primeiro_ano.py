# -*- coding: utf-8 -*-
"""aditivo_grande_no_primeiro_ano — acréscimo de 20% ou mais do contrato assinado nos primeiros doze meses.

Necessidade que aparece tão cedo já existia na licitação: ou o valor licitado estava a menor, ou o contrato cresceu sem nova disputa.
Soma os acréscimos que os próprios termos declaram em percentual do valor inicial e compara a data deles com a assinatura do contrato.
Forte: até 180 dias da assinatura, ou soma acima de 25%. Médio: de 20% a 25%, entre 181 e 365 dias. Reajuste e repactuação não entram.
Sem a data do contrato o processo fica de fora e é contado em `funil` (com_acrescimo_de_20 menos com_data_do_contrato): é lacuna, não é «regular».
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
_EXTRATO = re.compile(r"D\s*A\s*T\s*A\s+D\s*[AE]\s+A\s*S\s*S\s*I\s*N\s*A\s*T\s*U\s*R\s*A\s*:?\s*(\d{2}/\d{2}/\d{4})", re.I)
_DO_TERMO = r"contrato\s*(?:\w{{3,12}}\s+(?=n))?(?:n[º°o.]*\s*)?0*{num}\s*/\s*(?:20)?{ano}[^.;]{{0,60}}?(?:assinado|celebrado|firmado)\s+em\s+({data})"


def assinatura_do_contrato(docs: list[tuple[str, str]], contrato: str) -> tuple[date, str] | None:
    """(data, título do papel) da assinatura do contrato `n/aaaa`. Vale, nesta ordem: a assinatura eletrônica, a data ao pé e o extrato do papel que é o contrato; por último, a data que o termo cita.
    Data de outro ano que o do número não serve. Função pura."""
    num, ano = contrato.split("/")
    cita = re.compile(_DO_TERMO.format(num=num, ano=ano[2:], data=C.DATA_PADRAO), re.I)
    docs = [(tit, t) for tit, t in docs if not _TIT_FORA.search(tit)]
    proprios = [(tit, t) for tit, t in docs if not re.search(r"aditivo|apostil", tit, re.I) and contrato in {C.norm_contrato(x) for x in C.RE_CONTRATO_NO.findall(f"{tit} {t[:1500]}")}]
    for papeis, datas in ((proprios, lambda t: [C.data_assinatura_apos(t, 0, len(t))]), (proprios, lambda t: [str(P.data_ymd(m[3], P.mes_num(m[2]), m[1])) for m in P._RE_DATA_LOCAL.finditer(t)]),
                          (proprios, lambda t: [C.data_br(m[1]) for m in _EXTRATO.finditer(t)]), (docs, lambda t: [C.data_br(m[1]) for m in cita.finditer(t)])):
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
