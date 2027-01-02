# -*- coding: utf-8 -*-
"""A mesma pessoa atesta o serviço e, sozinha, autoriza o pagamento dele: falta a segregação de funções.

ORIGEM: Secretaria de Agricultura × Pavibras, contrato 016/2023, SEI-020001/000459/2026. O atesto da NF 3937 (131071531) tem a assinatura da autoridade máxima em 09/05/2026 e o «autorizo» (131567637) é só
dela, em 11/05/2026; a OB 2026OB01419, de R$ 725.920,25, saiu em 14/05/2026.

SINAL: despacho «autorizo o pagamento» com uma única assinatura, de quem também assinou o atesto mais recente, até 30 dias antes, e OB paga nos 30 dias seguintes.
  forte = ninguém mais assinou o atesto; medio = outros também assinaram.
FORA (por código): despacho com duas assinaturas, em que a autoridade manda e a outra pessoa só preparou o papel (6 dos 9 processos da primeira leitura); despacho que narra o autorizo de outro; atesto
posterior à autorização ou que não é o da nota paga (SEI-020001/001235/2025, doc 12: a nota era outra).
MEDIÇÃO (02/01/2027), nas 16.594 pastas da VM-1, 2.946 processos com os dois papéis assinados: antes, 0. Acendem 2, os dois médios e da mesma secretaria. Abertos os autos dos 2: 2 certos. Nenhum forte.
INOCENTES NÃO EXCLUÍDAS: a autoridade só deu o visto no atesto dos fiscais; substituição eventual por ato formal. O achado prova o acúmulo, não serviço não prestado.
LIMITE: compara o nome das assinaturas eletrônicas, que não sai no achado; quem autoriza direto no SIAFE, sem despacho, não aparece.
Norma: Lei 14.133/2021 arts. 5º e 7º, §1º (segregação de funções); Lei 4.320/1964 arts. 62 a 64.
"""
from __future__ import annotations

import re

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.autorizo_depois_da_ob import _NAO

ID = "mesma_pessoa_atesta_e_autoriza"
JANELA, JANELA_OB = 30, 30             # dias: do atesto ao «autorizo», e deste à OB
_TIT = re.compile(r"atest|autoriz|despacho de encaminhamento", re.I)
_FORA = re.compile(r"minuta|publica", re.I)
_ASS = re.compile(r"assinado eletronicamente por\s+(.{5,90}?)\s*,(.{0,160}?)\bem\s+(\d{2}/\d{2}/\d{4})", re.S)
_ATESTA = re.compile(r"\batest(?:o|amos|a-se)\b(?! (?:do|da|dos|de) )(?! de que)")
_AUTORIZA = re.compile(r"\bautorizo\b(?! \(?\d)[^.]{0,140}(?:programac\w+ de desembolso|liquidac|pagamento)")


def ler(texto: str, papel: str) -> dict | None:
    """{quem: {nome: (cargo, dia)}} do papel assinado que atesta (`atesto`) ou manda pagar (`autorizo`), ou None. Os nomes só servem para comparar: não saem daqui."""
    t = C.norm(texto)
    quem = {n.strip(): (cargo.strip(" ,"), d) for n, cargo, dia in _ASS.findall(t) if possivel(d := C.data_br(dia))}
    manda = next((m for m in _AUTORIZA.finditer(t) if not _NAO.search(t[max(0, m.start() - 60):m.end()])), None)
    if not quem or (manda is None) != (papel == "atesto") or papel == "atesto" and not _ATESTA.search(t):
        return None
    return {"quem": quem}


def julgar(atestos: list[dict], autorizos: list[dict], obs: list[dict]) -> list[dict]:
    """Um por despacho de autorização. Com duas assinaturas no despacho, quem manda é a autoridade e a outra só preparou: não conta."""
    out = []
    for b in autorizos:
        if len(b["quem"]) != 1:
            continue
        (nome, (cargo, dia)), = b["quem"].items()
        de = lambda a: min(d for _, d in a["quem"].values())
        a = max((a for a in atestos if de(a) <= dia), key=de, default=None)      # o atesto mais recente é o da nota que se manda pagar
        pagas = [o for o in obs if 0 <= (o["dia"] - dia).days <= JANELA_OB]
        if not a or nome not in a["quem"] or not pagas or not 0 <= (dias := (dia - a["quem"][nome][1]).days) <= JANELA:
            continue
        prox = min(o["dia"] for o in pagas)
        out.append({"grau": "medio" if len(a["quem"]) > 1 else "forte", "dias": dias, "atesto": a, "autorizo": b, "cargo_atesto": a["quem"][nome][0], "cargo_autorizo": cargo, "dia_atesto": a["quem"][nome][1],
                    "dia": dia, "outros_no_atesto": len(a["quem"]) - 1, "obs": [o for o in pagas if o["dia"] == prox]})
    return out


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    at, au = [], []
    for d in sel:
        titulo = str(d.get("titulo") or "")
        if not _FORA.search(titulo):
            papel, lista = ("atesto", at) if re.search("atest", titulo, re.I) else ("autorizo", au)
            if r := ler(C.ler(pasta, man, d, teto=20000), papel):
                lista.append({**r, "doc": C.numero_doc(d)})
    return ([{"processo": C.processo(pasta.name), "atestos": at, "autorizos": au}] if at and au else []), {"processos_com_os_dois_papeis": int(bool(at and au))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = []
    for b in brutos:
        suas = [{"numero": o["numero_ob"], "dia": d, "valor": float(o["valor"] or 0)} for o in obs.get(b["processo"], []) if (d := C.data_br(o["data_emissao"]))]
        for r in julgar(b["atestos"], b["autorizos"], suas):
            soma = round(sum(o["valor"] for o in r["obs"]), 2)
            achados.append({
                "processo": b["processo"], "grau": r["grau"], "dias": r["dias"], "valor_das_ob": soma, "fato": f"{b['processo']}|{r['autorizo']['doc']}",
                "prova": (f"{r['atesto']['doc']}: atesto assinado em {r['dia_atesto']:%d/%m/%Y} ({r['cargo_atesto']}{', com mais ' + str(r['outros_no_atesto']) + ' assinatura(s)' if r['outros_no_atesto'] else ', sem outra assinatura'}); "
                          f"{r['autorizo']['doc']}: «autorizo» o pagamento, assinado só pela mesma pessoa em {r['dia']:%d/%m/%Y} ({r['cargo_autorizo']}); OB seguinte: {', '.join(o['numero'] for o in r['obs'][:4])}, {r['obs'][0]['dia']:%d/%m/%Y}, R$ {C.fmt(soma)}"),
                "porque": ("quem declara que o serviço foi prestado não deve ser quem manda pagar: a segunda assinatura existe para conferir a primeira. Inocentes não excluídas: a autoridade só deu o visto no atesto dos fiscais; substituição "
                           "eventual por ato formal; outra nota do mesmo processo. Não prova serviço não prestado. Pedir o ato de designação dos fiscais e o de delegação do ordenador"),
                "fonte": "atesto e despacho de autorização nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_os_dois_papeis", 0), cob, achados, "data/sei_arquivo × SIAFE")
