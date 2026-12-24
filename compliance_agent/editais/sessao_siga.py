# -*- coding: utf-8 -*-
"""SESSÃO DO PREGÃO NO SIGA lida por código (24/12/2026, custo zero): quem ofertou quanto, quem caiu, quando e por quê.

Dono, 24/12: «as formas como as empresas sao desclassificadas nos certames e como a corrupcao ocorre pra determinada empresa
ganhar». A tela «Acompanhamento de Lances» e o chat vão impressos aos autos e nenhum programa as lia: a perícia por fatias via a
cláusula num trecho e a queda noutro, sem juntar. Aqui sai o QUADRO DO CERTAME; o juízo é de quem lê os autos.

    ler(texto)          → uma tela: pregão, lote, placar (proposta, lance), eliminados, mensagens com data e hora
    juntar(telas)       → {(pregão, lote): quadro}, somando as telas do mesmo processo
    sinais(quadro)      → fatos objetivos do quadro (nunca «fraude»); cada um traz a explicação inocente a conferir
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

_CNPJ = r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"
_RX_TELA = re.compile(r"Acompanhamento de Lances|LICITANTES (?:DESCLASSIFICADOS|INABILITADOS)|Sistema\s*:\s*Proponente", re.I)
_RX_PREGAO = re.compile(r"Acompanhamento de Lances\s*-\s*((?:PE|PD|PREG|CC|CE|DL)[^\n-]{0,6}?\s*\d{1,4}/\d{2,4})\s*-\s*([^\n(]{3,160})")
_RX_FORA = re.compile(r"LICITANTES (?:DESCLASSIFICADOS|INABILITADOS)")
_RX_UNIT = re.compile(r"Unit\.? Prop.{0,80}?Unit\.? Lance", re.S | re.I)      # item: unitário e total, na proposta e no lance
_RX_LOTE = re.compile(r"^\s*(?:Lote|Item)\s+(\d{1,3})\s*(?:-|\n)", re.M)
_RX_LOTE_FEITO = re.compile(r"para o (?:Lote|Item) (\d{1,3})", re.I)
_RX_LINHA = re.compile(rf"([A-ZÀ-Ü0-9][^()]{{2,170}}?)\s*\(({_CNPJ})\)\s*((?:R\$\s*[\d.]+,\d{{2,4}}\s*){{1,5}})")
_RX_MSG = re.compile(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s*-?\s*([^:\n]{3,90}?)\s*:\s*(.*?)"
                     r"(?=\n?\s*\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}|\n\s*(?:Enviar|Limpar|Legenda|Hist[óo]rico)\b|\Z)", re.S)
_RX_CAIU = re.compile(rf"Proponente\s+(.{{3,170}}?)\s*(?:\(({_CNPJ})\))?\s*(?:Desclassificado|Inabilitado)\s+para\s+o"
                      r"(?:\(s\))?\s+(?:Lote|Item)(?:\(?s\)?)?\s*(\d{1,3})(?:.{0,6}Justificativa\s*:\s*(.*))?", re.S | re.I)
_RX_VENC = re.compile(r"Defini[çc][ãa]o dos Vencedores|Proponentes Habilitados", re.I)
_RX_VENC_PREGAO = re.compile(r"((?:PE|PD|CC|CE|DL)\s*\d{1,4}/\d{2,4})\s*\n\s*Licita[çc][ãa]o Lances")
_RX_VENC_BLOCO = re.compile(r"^\s*(?:Lote|Item)\s+(\d{1,3})\s*(?:-|\n)(.*?)(?=^\s*(?:Lote|Item)\s+\d{1,3}\s*(?:-|\n)|\Z)", re.M | re.S)
_RX_VENC_LINHA = re.compile(r"^\s*\d{1,3}\s*-\s*([^\n]{3,150})\n\s*((?:R\$\s*[\d.]+,\d{2,4}\s*){1,2})", re.M)
_RX_DECLARADO = re.compile(r"Declarado Vencedor para o (?:Lote|Item) (\d{1,3})\s*:\s*(?:Proponente\s+)?(.{3,170}?)\.?$", re.I)
_RX_CONVOCA = re.compile(r"solicit|convoc|apresent|enviar|envio|prazo|encaminh", re.I)

# por que caiu, na ordem em que a frase decide (a 1ª que casa vence)
MOTIVOS = (
    ("pediu para sair", r"solicit\w+ (?:formalmente )?(?:a |sua )*(?:pr[óo]pria )?desclassifica|formalmente solicitou|desist|declin"),
    ("não respondeu ou não enviou", r"n[ãa]o\s+(?:\w+\s+){0,4}?(?:apresent|envi|respond|manifest|encaminh|anex)|aus[êe]ncia de (?:resposta|manifesta|envio)|"
                                    r"aus[êe]ncia de respostas?|transcorr\w+ o prazo|dentro do prazo|deix\w+ de (?:apresent|envi|encaminh)"),
    ("preço dito inexequível", r"inexequ"),
    ("preço acima do estimado", r"acima do (?:valor )?(?:estimad|m[áa]xim|refer)|superior ao (?:valor )?(?:estimad|m[áa]xim|refer)"),
    ("amostra ou catálogo reprovado", r"amostra|cat[áa]logo|prova de conceito"),
    ("atestado ou capacidade técnica", r"atestad|capacidade t[ée]cnic|qualifica[çc][ãa]o t[ée]cnic|acervo"),
    ("balanço, índice ou patrimônio", r"balan[çc]o|[íi]ndice|patrim[ôo]nio|econ[ôo]mico|garantia de proposta|capital social"),
    ("planilha de custos", r"planilha|composi[çc][ãa]o de custo|encargo|sal[áa]rio|\bCCT\b|conven[çc][ãa]o coletiva"),
    ("especificação do produto", r"especifica[çc]|n[ãa]o atende (?:ao|[àa]) (?:edital|termo|descri)|marca|modelo"),
    ("certidão, declaração ou documento", r"certid|declara[çc]|documenta|habilita|cadastr|assinatur"),
    ("impedida ou punida", r"san[çc][ãa]o|impedid|suspens|inid[ôo]ne|rescis[ãa]o"),
)
_RX_MOTIVOS = tuple((n, re.compile(p, re.I)) for n, p in MOTIVOS)


def limpo(texto: str) -> str:
    t = re.sub(r"[\ue000-\uf8ff]", "", str(texto or "").replace("\xa0", " "))
    t = re.sub(r"(\d{4})-\s*\n\s*(\d{2}\))", r"\1-\2", t)          # CNPJ partido na quebra de linha
    t = re.sub(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s*\n\s*(?=\w[^\n:]{2,60}:)", r"\1 - ", t)
    return re.sub(r"[ \t]+", " ", t)


def e_tela(texto: str) -> bool:
    return bool(_RX_TELA.search(texto or ""))


def _reais(s: str) -> list[float]:
    return [float(v.replace(".", "").replace(",", ".")) for v in re.findall(r"R\$\s*([\d.]+,\d{2,4})", s)]


def _nome(s: str) -> str:
    linhas = [x.strip() for x in s.strip().split("\n") if x.strip()]
    fim = max((i for i, x in enumerate(linhas) if re.match(r"(?:R\$|VL\.|Unit|Proponente|LICITANTES|Selecione|Aplicar|[\d,.]+%|-{4,})", x)), default=-1)
    return " ".join(linhas[fim + 1:])[-140:].strip(" -")


def _plano(s: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(c)).upper().split())


def motivo(texto: str) -> str | None:
    return next((n for n, rx in _RX_MOTIVOS if rx.search(texto or "")), None)


def _placar(t: str) -> list[dict]:
    corte = _RX_FORA.search(t)
    ativos, fora = (t[:corte.start()], t[corte.end():]) if corte else (t, "")
    por_item, placar = bool(_RX_UNIT.search(t)), []
    for parte, caiu in ((ativos, False), (fora, True)):
        for m in _RX_LINHA.finditer(parte):
            v = _reais(m[3])
            if por_item:                        # [unitário, total, unitário do lance, total do lance]
                v = [v[1], v[3]] if len(v) >= 4 else v[1:2]
            if v:
                placar.append({"nome": _nome(m[1]), "cnpj": re.sub(r"\D", "", m[2]), "proposta": v[0],
                               "lance": v[1] if len(v) > 1 else v[0], "eliminado": caiu})
    return placar


def ler(texto: str) -> dict | None:
    """Uma tela impressa do SIGA. None = não é tela de lances."""
    if not e_tela(texto):
        return None
    t = limpo(texto)
    pg = _RX_PREGAO.search(t)
    marcas = list(_RX_LOTE.finditer(t))
    if marcas:                                  # a mesma impressão pode trazer todos os lotes, um embaixo do outro
        blocos = [(int(m[1]), t[m.start():(marcas[i + 1].start() if i + 1 < len(marcas) else len(t))]) for i, m in enumerate(marcas)]
    else:
        feito = _RX_LOTE_FEITO.search(t.partition("ltimas 20 Mensagens")[0])
        blocos = [(int(feito[1]) if feito else None, t)]
    lotes: dict[int | None, list] = {}
    for lote, bloco in blocos:
        lotes.setdefault(lote, []).extend(_placar(bloco))
    msgs = []
    for m in _RX_MSG.finditer(t):
        try:
            em = datetime.strptime(m[1], "%d/%m/%Y %H:%M:%S")
        except ValueError:
            continue
        msgs.append({"em": em, "autor": m[2].strip(), "texto": " ".join(m[3].split())})
    return {"pregao": " ".join(pg[1].split()) if pg else None, "objeto": " ".join(pg[2].split()) if pg else None,
            "lotes": lotes, "mensagens": msgs}


def vencedores(texto: str) -> dict | None:
    """Tela «Definição dos Vencedores» → {pregao, lotes: {nº: (nome, valor)}}. None = não é essa tela."""
    if not _RX_VENC.search(texto or ""):
        return None
    t = limpo(texto)
    pg = _RX_VENC_PREGAO.search(t)
    lotes = {}
    for b in _RX_VENC_BLOCO.finditer(t):
        linhas = _RX_VENC_LINHA.findall(b[2])
        if len(linhas) == 1:                    # mais de um habilitado no lote: a tela não diz sozinha quem venceu
            lotes[int(b[1])] = (" ".join(linhas[0][0].split()), _reais(linhas[0][1])[0])
    return {"pregao": " ".join(pg[1].split()) if pg else None, "lotes": lotes} if lotes else None


def por_vencedor(quadros: dict[tuple, dict], telas: list[dict]) -> None:
    """Anota o vencedor DECLARADO em cada quadro. Tela sem o nº do pregão só serve se o processo tiver um pregão."""
    pregoes = {pg for pg, _ in quadros if pg}
    for v in telas:
        pg = v["pregao"] if v["pregao"] in pregoes else (next(iter(pregoes)) if len(pregoes) == 1 else None)
        for lote, (nome, valor) in v["lotes"].items():
            q = quadros.get((pg, lote))
            if q:
                _anota_vencedor(q, nome, valor)


def _anota_vencedor(q: dict, nome: str, valor: float | None) -> None:
    """O preço é o lance dele no placar do MESMO lote; o da tela de vencedores só vale se ele não estiver no placar lido."""
    p = next((p for p in q["placar"].values() if _plano(p["nome"]) == _plano(nome)), None)
    if p or valor:
        q["vencedor"] = {"nome": nome, "cnpj": p["cnpj"] if p else None, "lance": p["lance"] if p else valor}
        if p:
            p["eliminado"] = False


def juntar(telas: list[tuple[str, dict]]) -> dict[tuple, dict]:
    """[(doc_id, tela)] de UM processo → {(pregão, lote): quadro}. Quem apareceu eliminado numa tela posterior segue eliminado;
    a mensagem repetida entre telas conta uma vez."""
    out: dict[tuple, dict] = {}
    msgs: dict[str | None, dict] = {}
    for doc, x in telas:
        for m in x["mensagens"]:
            msgs.setdefault(x["pregao"], {})[(m["em"], m["autor"], m["texto"][:80])] = {**m, "doc": doc}
        for lote, placar in x["lotes"].items():
            q = out.setdefault((x["pregao"], lote), {"pregao": x["pregao"], "lote": lote, "objeto": x["objeto"],
                                                     "placar": {}, "docs": []})
            q["docs"].append(doc)
            for p in placar:
                a = q["placar"].get(p["cnpj"])
                q["placar"][p["cnpj"]] = {**p, "lance": min(p["lance"], a["lance"]) if a and a["lance"] > 0 else p["lance"],
                                          "eliminado": p["eliminado"] or bool(a and a["eliminado"]), "doc": doc}
    for (pg, lote), q in out.items():
        q["mensagens"] = sorted(msgs.get(pg, {}).values(), key=lambda m: m["em"])
        q["quedas"] = _quedas(q["mensagens"], lote)
        for c in q["quedas"]:
            p = q["placar"].get(c["cnpj"] or "")
            if p:
                p["eliminado"] = True
        for m in q["mensagens"]:                # «Declarado Vencedor para o Lote 1: Proponente X»
            d = _RX_DECLARADO.search(m["texto"])
            if d and int(d[1]) == lote:
                _anota_vencedor(q, d[2].strip(" ."), None)
    return out


def _quedas(msgs: list[dict], lote: int | None) -> list[dict]:
    out, vistos, ultima = [], set(), None
    for i, m in enumerate(msgs):
        c = _RX_CAIU.search(m["texto"])
        if not c or (lote is not None and int(c[3]) != lote):
            continue
        cnpj, nome = re.sub(r"\D", "", c[2] or ""), " ".join(c[1].split())
        if (cnpj or nome) in vistos:
            continue
        vistos.add(cnpj or nome)
        # tempo de chance: da 1ª fala depois da queda anterior, no mesmo dia, até esta queda
        inicio = next((x["em"] for x in msgs[:i] if ultima and x["em"] > ultima and x["em"].date() == m["em"].date()), None)
        chance = round((m["em"] - inicio).total_seconds() / 60) if inicio else None
        ultima = m["em"]
        p2 = _plano(nome).split()[:2]
        chave = p2[0] if p2 and len(p2[0]) >= 6 else " ".join(p2)
        antes = [x for x in msgs[:i] if "sistema" not in x["autor"].lower()]
        dela = [x for x in antes if chave and (chave in _plano(x["texto"]) or (cnpj and c[2] in x["texto"]))]
        # o porquê: a justificativa do próprio registro; senão a fala do pregoeiro que cita a empresa até 60 min antes
        fala = next((x for x in reversed(dela) if (m["em"] - x["em"]).total_seconds() <= 3600), None)
        # aviso único para várias («…deverão ser INABILITADAS»), dado minutos antes sem repetir cada nome
        fala = fala or next((x for x in reversed(antes) if (m["em"] - x["em"]).total_seconds() <= 1800
                             and re.search(r"inabilit|desclassific", x["texto"], re.I)), None)
        porque = (c[4] or "").strip() or (fala or {}).get("texto") or ""
        pedido = next((x for x in dela if _RX_CONVOCA.search(x["texto"]) and x is not fala), None)
        out.append({"em": m["em"], "cnpj": cnpj, "nome": nome, "porque": porque[:600], "motivo": motivo(porque),
                    "min_desde_pedido": round((m["em"] - pedido["em"]).total_seconds() / 60) if pedido else None,
                    "min_de_chance": chance, "doc": m["doc"]})
    return out


SILENCIO_MIN = 15    # caiu «por não responder» com até 15 min de chat (a outra ponta do prazo: ver o aviso de reabertura)
ESCALA = 5.0        # lance 5× menor que o do vencedor é outra unidade de medida (unitário × total) ou erro de digitação


def sinais(q: dict) -> dict:
    """Fatos do quadro. `mais_baratos_fora`: quem caiu com lance menor que o do vencedor DECLARADO, e a diferença.
    Sem vencedor declarado nos autos lidos, a diferença fica None (INDISPONÍVEL), nunca zero."""
    ativos = sorted((p for p in q["placar"].values() if not p["eliminado"] and p["lance"] > 0), key=lambda p: p["lance"])
    fora = [p for p in q["placar"].values() if p["eliminado"]]
    # a tela é paginada: quem sobrou nela NÃO é o vencedor. Só o vencedor declarado sustenta a diferença de preço
    venc = q.get("vencedor")
    s: dict = {"participantes": len(q["placar"]), "eliminados": len(fora), "restou": ativos[0] if ativos else None, "vencedor": venc,
               "mais_baratos_fora": [], "diferenca": None, "diferenca_pct": None, "sem_motivo_na_tela": 0, "fora_de_escala": 0}
    if venc and venc["lance"] > 0 and q["lote"] is not None:
        baratos = [p for p in fora if 0 < p["lance"] < venc["lance"] and p["cnpj"] != venc["cnpj"]]
        s["mais_baratos_fora"] = sorted((p for p in baratos if p["lance"] * ESCALA >= venc["lance"]), key=lambda p: p["lance"])
        s["fora_de_escala"] = len(baratos) - len(s["mais_baratos_fora"])
        if s["mais_baratos_fora"]:
            m = s["mais_baratos_fora"][0]["lance"]
            s["diferenca"], s["diferenca_pct"] = round(venc["lance"] - m, 2), round((venc["lance"] / m - 1) * 100, 1)
    s["sem_motivo_na_tela"] = sum(1 for c in q["quedas"] if not c["porque"])
    s["queda_em_minutos"] = [c for c in q["quedas"] if c["min_desde_pedido"] is not None and c["min_desde_pedido"] < 120]
    s["silencio_em_minutos"] = [c for c in q["quedas"] if c["motivo"] == MOTIVOS[1][0] and c["min_de_chance"] is not None
                                and c["min_de_chance"] <= SILENCIO_MIN]
    return s
