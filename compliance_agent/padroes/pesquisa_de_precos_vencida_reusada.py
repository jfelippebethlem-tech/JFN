# -*- coding: utf-8 -*-
"""Preço justificado com pesquisa de outro processo que o próprio órgão diz estar vencida.

ORIGEM: SEI-080002/021573/2026 (Fundação Saúde, TAC), despacho 140066411: «pesquisa de preços realizada no processo SEI-080002/031709/2025, cuja validade expirou aproximadamente um mês antes da instrução do
presente processo, entende-se que o reduzido lapso temporal (…) não comprometeu a representatividade dos valores». A mesma frase se repete em dezenas de pagamentos. Parecer 133792823 (080002/011126/2026):
«recomenda-se que a pesquisa de preços seja realizada nos autos do processo instruído para a celebração do TAC».

SINAL: despacho, parecer ou relatório do processo PAGO apoia o preço em pesquisa feita em outro processo, citado pelo número, e admite por escrito que a validade dela expirou.
  medio = a mesma pesquisa vencida serviu a 10 pagamentos ou mais, ou o processo dela é de dois anos ou mais antes do pagamento; fraco = o resto. Nunca forte: os 71 com processo de 2024 dizem que a pesquisa venceu há cerca de um mês, sinal de que foi refeita no processo antigo.
FORA (por código): aviso do Diário Oficial de que um processo «consta em fase de pesquisa de mercado»; número que é só rodapé («/ pg. 12»); número em outra frase; proposta da própria empresa; pago abaixo de R$ 50 mil.
NÃO é achado: usar a mesma pesquisa, ainda válida, em pagamentos do mesmo período; nem o ano do processo da pesquisa sozinho.
MEDIÇÃO (02/01/2027), acervo inteiro: 39.448 processos lidos, 1.868 citam pesquisa de outro processo; 382 pagos admitem que ela venceu, R$ 383.451.329,70, quase tudo da Fundação Saúde; 7 de 7 lidos certos.
  A primeira versão também acendia só pela idade (152 casos): de 22 lidos, a maioria era falso («não foi elaborada com base na pesquisa», «preços convalidados», «atualizados com o IPCA»). Retirado.
INOCENTES NÃO EXCLUÍDAS: venceu há poucas semanas e o preço não mudou (é o que o setor alega); pesquisa refeita depois dentro do processo antigo (o ano do número não é a data da pesquisa); valores corrigidos por índice; a pesquisa velha é só uma de várias fontes.
Norma: Decreto estadual 48.816/2023 (pesquisa de preços); Lei 14.133/2021 art. 23, §1º; Lei 8.666/1993 art. 15, V, e art. 43, IV.
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C

ID = "pesquisa_de_precos_vencida_reusada"
PISO, ROTINA, ANOS = 50_000.0, 10, 2
_TIT = re.compile(r"despacho|parecer|relat[óo]rio|nota t[eé]c|informa|manifesta|justificat", re.I)
_TIT_FORA = re.compile(r"edital|minuta|contrato|proposta|publica|di[áa]rio|termo de refer", re.I)
_CITA = re.compile(r"(?:pesquisas?|cota[çc][õo]es|cota[çc][ãa]o)\s+(?:mercadol[óo]gicas?|(?:de|do)\s+(?:pre[çc]os?|mercado))[^.;()]{0,80}?\b(?:processos?|SEI|autos|n[º°])\b[^.;()]{0,25}?(\d{6}/\d{6}/20\d\d)(?!\s*/\s*pg)", re.I)
_VENCEU = re.compile(r"cuj[ao]s?\s+(?:prazo\s+de\s+)?(?:validade|vig[êe]ncia)\s+(?:j[áa]\s+)?(?:expirou|havia\s+(?:sido\s+superad[ao]|expirado|vencido)|venceu|encontra-se\s+(?:expirad|vencid)|est[áa]\s+(?:expirad|vencid))|(?:pesquisa|cota[çc][ãa]o)[^.;]{0,120}?\b(?:expirada|vencida)\b", re.I)
_NEGA = re.compile(r"\bn[ãa]o\s+(?:\w+\s+){0,2}(?:expir|venc|utiliz|foi\s+utiliz|pode)", re.I)
_LISTA = re.compile(r"fase\s+de\s+$", re.I)


def citacoes(texto: str, eu: str) -> list[dict]:
    """[{pesquisa, venceu, ini, fim}]: pesquisas de OUTRO processo que o papel usa para o preço. Uma por processo citado. Função pura."""
    t = re.sub(r"(?<=\d)\s*/\s*(?=\d)", "/", re.sub(r"(?:\\n|\s)+", " ", texto or ""))
    out: dict[str, dict] = {}
    for m in _CITA.finditer(t):
        p = m.group(1)
        if p == eu or _LISTA.search(t[max(0, m.start() - 12):m.start()]):
            continue
        depois = re.split(r"[.;](?:\s|$)", t[m.start():m.end() + 160])[0]
        venceu = bool(_VENCEU.search(depois)) and not _NEGA.search(depois)
        if p not in out or (venceu and not out[p]["venceu"]):
            out[p] = {"pesquisa": p, "venceu": venceu, "trecho": t[max(0, m.start() - 60):m.end() + 200]}
    return list(out.values())


def velha(pesquisa: str, ano_pago: int | None) -> bool:
    return bool(ano_pago) and ano_pago - int(pesquisa[-4:]) >= ANOS


def grau(venceu: bool, e_velha: bool, vezes: int) -> str | None:
    """`vezes` = pagamentos em que a mesma pesquisa foi usada já vencida. Função pura."""
    if not venceu:
        return None
    return "medio" if e_velha or vezes >= ROTINA else "fraco"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    eu, achou = C.processo(pasta.name), {}
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        for x in citacoes(C.ler(pasta, man, d, 80_000) or "", eu):
            if x["pesquisa"] not in achou or (x["venceu"] and not achou[x["pesquisa"]]["venceu"]):
                achou[x["pesquisa"]] = {**x, "processo": eu, "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:80]}
    return list(achou.values()), {"processos_lidos": 1, "citam_pesquisa_de_outro_processo": int(bool(achou))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, sorted({b["processo"] for b in brutos})) if brutos else {}
    finally:
        con.close()
    vivos = []
    for b in brutos:
        o = obs.get(b["processo"], [])
        pago = C.pago(o)
        if pago is None or pago < PISO:
            continue
        anos = [d.year for x in o if (d := C.data_br(x["data_emissao"]))]
        vivos.append({**b, "pago": pago, "velha": velha(b["pesquisa"], min(anos) if anos else None)})
    vezes = Counter(b["pesquisa"] for b in vivos if b["venceu"])
    por: dict[str, tuple[int, dict, str]] = {}
    for b in vivos:
        if g := grau(b["venceu"], b["velha"], vezes[b["pesquisa"]]):
            nota = {"fraco": 0, "medio": 1, "forte": 2}[g]
            if b["processo"] not in por or nota > por[b["processo"]][0]:
                por[b["processo"]] = (nota, b, g)
    achados = []
    for _, b, g in por.values():
        motivo = [m for m, v in ((f"o papel admite que ela já tinha vencido; a mesma pesquisa vencida serviu a {vezes[b['pesquisa']]} pagamento(s)", b["venceu"]),
                                 (f"o processo da pesquisa é de {b['pesquisa'][-4:]}, {ANOS} anos ou mais antes do pagamento", b["velha"])) if v]
        achados.append({"processo": b["processo"], "grau": g, "fato": f"{b['processo']}|{b['pesquisa']}",
                        "prova": C.mascarar_cpf(f"{b['titulo']}, {b['doc']}: «{b['trecho'].strip()}». Pesquisa do processo SEI-{b['pesquisa']}: {'; '.join(motivo)}. Pago no processo: R$ {C.fmt(b['pago'])}"),
                        "porque": ("o preço pago foi comparado com pesquisa de outro processo que já tinha vencido. Abrir a pesquisa de origem, ver a data de cada cotação e quem cotou, e comparar com preço da época do serviço. "
                                   "Inocentes não excluídas: pesquisa refeita depois no processo antigo; valor corrigido por índice; havia outras fontes atuais. Não prova preço alto. "
                                   "Norma: Decreto estadual 48.816/2023; Lei 14.133/2021 art. 23, §1º"),
                        "fonte": "despachos e pareceres nos autos (SEI) × SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_lidos", 0), cob, achados, "data/sei_arquivo × SIAFE")
