# -*- coding: utf-8 -*-
"""O mesmo vídeo ou publicação na internet, pelo mesmo valor, em duas linhas da cobrança ou em dois processos.

ORIGEM (perícia, conferido em 1º/01/2027): SEI-080001/036551/2026, planilha de prestação de contas 143058418: «Doação de órgãos - Apoio RJ Transplantes» e
«Doação de órgãos - Cirurgia transplante» trazem o mesmo link (youtu.be/WhGz9oU62-4), os mesmos 16,05 minutos e os mesmos R$ 7.091,05 cada.

SINAL: em planilha, relatório, medição ou nota, o endereço de UM conteúdo (vídeo, publicação, arquivo) seguido do valor da linha:
  · o mesmo endereço com o mesmo valor em duas linhas do mesmo documento;
  · o mesmo endereço com o mesmo valor em documentos de processos diferentes.
  forte = R$ 5.000,00 ou mais cobrados de novo; medio = menos que isso.
FORA (por código): endereço repetido com valor diferente (roteiro, gravação e legenda do mesmo vídeo são serviços distintos; só contado); a mesma planilha
juntada de novo no processo; página inicial, perfil ou canal, que não é um conteúdo.
INOCENTES NÃO EXCLUÍDAS: erro de digitação do endereço, com dois vídeos reais (pedir os dois arquivos); serviço pago por exibição, e não por produção;
processo refeito no lugar de outro cancelado.
Achado é a linha COBRADA; pagamento, só com a OB (`valor_pago_ob`, do processo inteiro).
Norma: Lei 4.320/1964 art. 63, §2º, III (comprovação da entrega); Lei 14.133/2021 art. 140.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "mesmo_link_cobrado_duas_vezes"
FORTE = 5_000.0
_TIT = re.compile(r"planilha|relat[oó]rio|presta[cç][aã]o de contas|medi[cç][aã]o|comprova|nota fiscal|\bnf|entrega|anexo", re.I)
_TIT_FORA = re.compile(r"proposta|cota[cç]|or[cç]amento|contrato|edital|termo de refer|parecer", re.I)
_LINK = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|live/)|vimeo\.com/|instagram\.com/(?:[\w.]+/)?(?:p|reel|tv)/|tiktok\.com/@[\w.]+/video/|"
                   r"facebook\.com/(?:watch/?\?v=|reel/|[\w.]+/(?:videos|posts)/)|drive\.google\.com/file/d/)([\w-]{6,})")
_LINHA = re.compile(r"\S{0,40}((?: (?:R\$ ?)?\d[\d.]*(?:,\d+)?)+)")      # só números logo depois do endereço: a linha da cobrança


def cobrancas(texto: str) -> list[tuple[str, float, str]]:
    """[(endereço do conteúdo, valor da linha, trecho)]. O valor é o último «R$» da sequência de números que segue o endereço. Função pura."""
    t, out = re.sub(r"\s+", " ", texto or ""), []
    for m in _LINK.finditer(t):
        linha = _LINHA.match(t, m.end())
        v = re.findall(r"R\$ ?(" + C.MOEDA + r")", linha[1]) if linha else []
        if v and C.num(v[-1]) > 0:
            out.append((m[0], C.num(v[-1]), C.trecho(t, max(0, m.start() - 110), linha.end(), 0)))
    return out


def _do_processo(pasta, man, sel):
    cob, linhas = collections.Counter(), []
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        cs = cobrancas(C.ler(pasta, man, d) or "")
        cob["linhas_com_endereco_e_valor"] += len(cs)
        linhas += [{"link": k, "valor": v, "trecho": x, "doc": C.numero_doc(d)} for k, v, x in cs]
    return ([{"processo": C.processo(pasta.name), "linhas": linhas}] if linhas else []), cob


def montar(brutos: list[dict], cob: dict) -> list[dict]:
    onde = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    for b in brutos:
        for x in b["linhas"]:
            onde[x["link"]][b["processo"]][x["doc"]].append(x)
    por = collections.defaultdict(list)
    for link, procs in onde.items():
        valores = collections.Counter()
        for docs in procs.values():                       # a planilha juntada de novo não conta: vale o documento em que a linha mais se repete
            melhor = collections.Counter()
            for xs in docs.values():
                melhor |= collections.Counter(x["valor"] for x in xs)
            valores += melhor
        repetidos = {v: n for v, n in valores.items() if n >= 2}
        cob["endereco_repetido_com_outro_valor"] = cob.get("endereco_repetido_com_outro_valor", 0) + int(not repetidos and sum(valores.values()) > 1)
        for v, n in repetidos.items():
            xs = [(p, x) for p, docs in sorted(procs.items()) for x in max(docs.values(), key=lambda d: sum(y["valor"] == v for y in d)) if x["valor"] == v]
            dono = max({p for p, _ in xs}, key=lambda p: (p.rsplit("/", 1)[-1], p))      # o mais novo é o que cobra de novo
            por[dono].append({"link": link, "valor": v, "vezes": n, "a_mais": round(v * (n - 1), 2), "processos": sorted({p for p, _ in xs}),
                              "docs": list(dict.fromkeys(x["doc"] for _, x in xs)), "trechos": [f"{p} {x['doc']}: \"{x['trecho'][:210]}\"" for p, x in xs[:2]]})
    out = []
    for p, itens in por.items():
        itens.sort(key=lambda i: -i["a_mais"])
        total = round(sum(i["a_mais"] for i in itens), 2)
        out.append({
            "processo": p, "grau": "forte" if total >= FORTE else "medio", "valor_repetido": total, "conteudos": len(itens),
            "outros_processos": sorted({q for i in itens for q in i["processos"]} - {p})[:10], "docs": list(dict.fromkeys(d for i in itens for d in i["docs"]))[:20],
            "prova": f"{len(itens)} conteúdo(s) cobrado(s) mais de uma vez pelo mesmo valor, R$ {C.fmt(total)} a mais: "
                     + " | ".join(f"{i['link']} ({i['vezes']} vezes, R$ {C.fmt(i['valor'])}): " + " × ".join(i["trechos"]) for i in itens[:2]),
            "porque": ("o mesmo endereço e o mesmo valor em duas linhas indicam uma entrega só, cobrada duas vezes. Inocentes não excluídas: endereço digitado errado, "
                       "com dois vídeos reais; pagamento por exibição; processo refeito no lugar de outro. Requerer os dois arquivos e a data de publicação"),
            "fonte": "planilha ou relatório de entrega nos autos (data/sei_arquivo)"})
    return sorted(out, key=lambda a: -a["valor_repetido"])


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = montar(brutos, cob)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
