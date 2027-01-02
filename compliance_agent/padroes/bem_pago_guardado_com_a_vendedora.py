# -*- coding: utf-8 -*-
"""Bem comprado e pago que ficou guardado com a própria empresa que vendeu.

ORIGEM: SEI-080005/000631/2022, Instituto Vital Brazil × MDL Souza: linhas de blíster de R$ 70.480.000,00 pagas em 15/09/2022; em 01/12/2022 o instituto autorizou mandá-las «para a empresa fornecedora»
(docs. 43571853 e 43574005) e elas só voltaram em 24/06/2024. Outros lidos no original em 02/01/2027: equipamentos da Jucerja
(220005/003320/2025, R$ 3.237.129,59, medidos sem a planilha prever) e aço de ponte da SECID (510001/001505/2025).

SINAL: despacho, relatório, ofício ou declaração dos autos diz que o bem fica com a contratada como «fiel depositária», ou que foi guardado, armazenado ou transferido para a empresa fornecedora.
  forte = o processo tem R$ 1 milhão ou mais em OB paga; medio = menos, ou pagamento não achado pelo número do processo. Abaixo de R$ 100 mil pagos não entra. Aço e estrutura metálica de obra, e depósito só «até início da distribuição»: no máximo medio.
FORA (por código): edital, minuta, contrato, proposta e estatuto (cláusula geral); bem alugado, em comodato, leiloado ou apreendido; conserto e garantia; doação fiscalizada pelo Ministério Público.
MEDIÇÃO (02/01/2027), acervo inteiro (43.734 pastas, 39.438 processos lidos): 7 achados, 5 fortes; lidos um a um, 6 certos e 1 falso (cláusula de entrega, corrigida com teste). Novos: 330001/000543/2024
(R$ 18.939.628,96) e 330001/000444/2026 (R$ 2.940.912,73), ambos com termo «compromisso de fiel depositário»: lidos
  nos autos, a planilha tem item próprio «apenas o fornecimento do aço, exclusive montagem», houve vistoria com fotos e o aço foi montado depois. Por isso obra não passa de medio.
  Livros da Educação (030001/056588/2025, R$ 30.131.810,59): entregues às escolas de 08/04 a 03/06/2025 e pagos em 18/06: depósito temporário, explicado. O caso de origem foi lido em pasta capturada no mesmo dia, fora dessa medição.
INOCENTES NÃO EXCLUÍDAS: entrega parcelada prevista no contrato, com termo de guarda e seguro; obra do local atrasada por motivo provado; material de obra pago por marco previsto no edital.
Norma: Lei 4.320/1964 arts. 62 e 63, §2º, III; Lei 14.133/2021 arts. 140, II, e 145; Lei 13.303/2016 art. 31.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "bem_pago_guardado_com_a_vendedora"
PISO, GRANDE = 100_000.0, 1_000_000.0
_TIT = re.compile(r"despacho|relat[óo]rio|of[íi]cio|declara|anexo|termo|atest|correspond|nota t[eé]c|carta|e-?mail|recib", re.I)
_TIT_FORA = re.compile(r"edital|minuta|contrato|proposta|estatuto|termo de refer|estudo t|modelo|legisla|resolu|portaria|sicaf|certid|parecer|impugna|esclarec", re.I)
_EMPRESA = r"(?:empresa\s+(?:fornecedora|contratada|vendedora)|contratada|fornecedora|vendedora)"
_BEM = r"(?:equipamentos?|m[áa]quinas?|bens|materia(?:l|is)|m[óo]ve(?:l|is)|mobili[áa]rios?|livros?|itens|ve[íi]culos?|aparelhos?|computadores|estruturas?|a[çc]o|kits?)"
_FIEL = re.compile(r"fi[ée]l\s+deposit[áa]ri[oa]", re.I)
_GUARDA = re.compile(rf"\b{_BEM}\b[^.;]{{0,120}}?\b(?:transferid[oa]s?|guardad[oa]s?|armazenad[oa]s?|depositad[oa]s?|estocad[oa]s?|sob\s+a\s+guarda)\b[^.;]{{0,25}}?\b(?:para|n[ao]|com|d[ao]|pel[ao]|junto\s+[àa]|nas\s+depend[êe]ncias\s+da|no\s+(?:galp[ãa]o|dep[óo]sito)\s+da)\s+(?:a\s+|pr[óo]pria\s+)*{_EMPRESA}\b", re.I)
_FORA = re.compile(r"locad[oa]|loca[çc][ãa]o|aluguel|comodato|leil|apreen|infra[çc]|penhora|reboque|reserva\s+de\s+dom[íi]nio|alien[aç]\w+\s+fiduci|minist[ée]rio\s+p[úu]blico|doa[çc][ãa]o|conserto|assist[êe]ncia\s+t[ée]cnica|"
                   r"manuten[çc][ãa]o\s+corretiva|estacionamento|recinto\s+alfandeg|software|dados|guarda\s+conson[âa]ncia|prontu[áa]rio|arquivo", re.I)
_PESSOA = re.compile(r"(?:representad[oa]\s+(?:neste\s+ato\s+)?por|ID:?\s*\d+)\s*.{3,90}?(?=,|ANALISTA|ASSESSOR|DIRETOR|COORDENADOR|$)", re.I)
_OBRA = re.compile(r"\ba[çc]os?\b|estruturas?\s+met[áa]lic|chapas?\s+met[áa]lic|viaduto|\bponte\b", re.I)
_ATE = re.compile(r"deposit[áa]ri[oa]\b.{0,20}?\bat[ée]\s+(?:o\s+)?in[íi]cio\s+da\s+(?:distribui|entrega)", re.I)
_COMPRADO = re.compile(rf"\b{_BEM}\b", re.I)


def guardas(texto: str) -> list[dict]:
    """[{forma, ini, fim}]: trechos em que o papel deixa o bem com a empresa que vendeu. Função pura."""
    t, out = texto or "", []
    for forma, rx in (("fiel depositária", _FIEL), ("guarda com a fornecedora", _GUARDA)):
        for m in rx.finditer(t):
            perto = t[max(0, m.start() - 350):m.end() + 250]
            if _FORA.search(perto) or not _COMPRADO.search(perto) or not re.search(rf"\b(?:{_EMPRESA}|empresa)\b", perto, re.I):
                continue
            out.append({"forma": forma, "ini": m.start(), "fim": m.end()})
            break
    return out


def grau(pago: float | None, obra: bool = False) -> str | None:
    """`pago` = soma das OBs pagas do processo; None = nenhuma com esse número. `obra` = aço ou estrutura a montar, que a planilha pode pagar antes. Função pura."""
    return "medio" if pago is None else None if pago < PISO else "forte" if pago >= GRANDE and not obra else "medio"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    for d in sel:
        tit = str(d.get("titulo") or "")
        if _TIT_FORA.search(tit):
            continue
        t = re.sub(r"(?:\\n|\s)+", " ", C.ler(pasta, man, d, 60_000) or "")
        if g := guardas(t):
            return [{"processo": C.processo(pasta.name), "forma": g[0]["forma"], "doc": C.numero_doc(d), "titulo": tit[:80], "obra": bool(_OBRA.search(t[:6000]) or _ATE.search(t)), "trecho": _PESSOA.sub("[representante]", C.trecho(t, g[0]["ini"], g[0]["fim"], 260))}], {"processos_lidos": 1, "com_guarda_escrita": 1}
    return [], {"processos_lidos": 1}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados, cob["pago_abaixo_do_piso"] = [], 0
    for b in brutos:
        pago = C.pago(obs.get(b["processo"], []))
        if not (g := grau(pago, b["obra"])):
            cob["pago_abaixo_do_piso"] += 1
            continue
        achados.append({"processo": b["processo"], "grau": g, "fato": f"{b['processo']}|{b['doc']}",
                        "prova": C.mascarar_cpf(f"{b['titulo']}, {b['doc']}: «{b['trecho']}». " + (f"Pago no processo: R$ {C.fmt(pago)}" if pago is not None else "Nenhuma ordem bancária com este número de processo: procurar o processo de pagamento")),
                        "porque": ("bem pago tem de estar com o Estado. Pedir o termo de recebimento, o termo de guarda com prazo e seguro, a nota de remessa e de retorno, os números de série, e vistoriar o local. "
                                   "Inocentes não excluídas: entrega parcelada prevista no contrato; obra do local atrasada por motivo provado; material de obra pago por marco do edital. Não prova que o bem não existe. "
                                   "Norma: Lei 4.320/1964 arts. 62 e 63; Lei 14.133/2021 arts. 140 e 145"),
                        "fonte": "despachos, relatórios e declarações nos autos (SEI) × SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_lidos", 0), cob, achados, "data/sei_arquivo × SIAFE")
