# -*- coding: utf-8 -*-
"""Contratação direta ratificada depois de a Ordem Bancária ao mesmo credor já ter saído.

ORIGEM (perícia, conferido em 1º/01/2027): LOTERJ, SEI-150013/000410/2025: 2026OB00357, R$ 12.826,50, de 04/05/2026; o ato «RATIFICO a INEXIGIBILIDADE DE
LICITAÇÃO em favor da CIBELAE» (doc 131407620) é de 08/05/2026 e saiu no Diário Oficial em 21/05/2026 (doc 132414659).

SINAL: a PRIMEIRA ratificação assinada do processo é 3 dias úteis ou mais posterior à primeira OB paga ao credor que ela nomeia (CNPJ, ou duas palavras do nome).
  forte = sem autorização de contratação assinada, nem divulgada no PNCP, antes da OB entre as peças lidas; medio = há essa autorização (no caso de
origem, o ato divulgado no PNCP em 19/09/2025, doc 131358683), ou a OB é de mais de 60 dias úteis antes (contrato que já corria).
MEDIDO em 01/01/2027 nas 16.594 pastas da VM-1: 99 processos com ratificação assinada, 19 com OB, nenhum aceso; o de origem só está no acervo inteiro, que falta rodar de novo com esta mudança.
Irmã de `autorizo_depois_da_ob`, que olha a ordem de PAGAMENTO; aqui é o ato que permite CONTRATAR sem licitação.
Ato sem a linha da assinatura, ou só no Diário Oficial, conta pela data escrita nele: serve para achar a primeira ratificação (SEI-050002/000102/2025).
FORA (por código): minuta; processo com ato anterior que o texto não deixa datar (SEI-180001/000032/2026);
retificação, republicação e ato que torna outro sem efeito; OB a credor que o ato não nomeia.
INOCENTES NÃO EXCLUÍDAS: ratificação anterior fora do arquivo; OB de contrato anterior do mesmo credor no mesmo processo; serviço público
por adesão, pago enquanto o ato era refeito. Na Lei 14.133/2021 o que se exige é a autorização da autoridade (art. 72, VIII): com ela antes, a falha é de forma.
Norma: Lei 14.133/2021 art. 72, VIII e par. único; Lei 8.666/1993 art. 26 (processos do regime antigo); Lei 4.320/1964 arts. 62 e 63.
"""
from __future__ import annotations

import re

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.autorizo_depois_da_ob import uteis

ID = "ratificacao_depois_da_ob"
MINIMO_DIAS = 3              # dias úteis: abaixo disso é o tempo de emitir, assinar e enviar a OB
MAXIMO_FORTE = 60            # dias úteis: acima disso a OB costuma ser de contrato que já corria
_TIT = re.compile(r"ratific|inexigib|dispensa|contrata[cç][aã]o direta|autoriz|\bpncp\b|^\s*\d{7,9}\s*$", re.I)
_TIT_ATO = re.compile(r"ratific|\bato de (?:inexig|dispensa)", re.I)
_FORA = re.compile(r"minuta|parecer|checklist|nota de autoriza", re.I)
_RATIFICO = re.compile(r"\bratifico\b[^.]{0,80}(?:dispensa|inexigib|contratac)")
_REFEITO = re.compile(r"\bretific|sem efeito|republica|convalid")
_AUTORIZO = re.compile(r"\bautorizo\b[^.]{0,120}(?:contratac|dispensa|inexigib|despesa|aquisic)")
_PNCP = re.compile(r"ato que autoriza a contratacao direta\b.{0,900}?\bdata de divulgacao no pncp:? (\d{2}/\d{2}/\d{4})")
_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,?\s*em\s+(\d{2}/\d{2}/\d{4})")
_FECHO = re.compile(r"(?:rio de janeiro|niteroi)\s*,\s*(\d{1,2})\s+(?:de\s+)?" + C.MES + r"\s+(?:de\s+)?(20\d{2})")
_DESPACHO_DE = re.compile(r"\bde (\d{2}/\d{2}/20\d{2})\b")
PAGINA_DO_DIARIO = 6000      # caracteres: acima disso o documento é página de Diário Oficial, com atos de vários processos
_GENERICO = {"ltda", "eireli", "empresa", "comercio", "servicos", "servico", "industria", "brasil", "brasileira", "estado", "janeiro", "nacional", "associacao", "fundacao",
             "instituto", "companhia", "sociedade", "consultoria", "engenharia", "construcoes", "solucoes", "para", "municipio", "secretaria", "saude", "contratacao"}


def _assinatura(t: str):
    return min((d for x in _ASS.findall(t) if (d := C.data_br(x)) and possivel(d)), default=None)


def ler(texto: str, processo: str = "") -> dict | None:
    """{em, texto} do ato que ratifica a contratação direta; `texto` = o trecho que nomeia o favorecido. Sem a linha da assinatura vale a data escrita no ato
    («Rio de Janeiro, 16 de junho de 2025») ou no Diário Oficial («DESPACHO DO PRESIDENTE DE 16/06/2025»), desde que o ato seja do `processo`."""
    t = C.norm(texto)
    for m in _RATIFICO.finditer(t):
        antes, depois = t[max(0, m.start() - 1500):m.start()], t[m.start():m.end() + 900].split("assinado eletronicamente")[0]
        if _REFEITO.search(antes[-150:] + m.group()):
            continue
        em = _assinatura(t)
        if not em and (len(t) < PAGINA_DO_DIARIO or (processo and processo in antes[-200:])):
            f, d = _FECHO.search(depois), _DESPACHO_DE.findall(antes[-600:])
            em = C.data_ymd(f[3], C.mes_num(f[2]), f[1]) if f else C.data_br(d[-1]) if d else None
        if em:
            return {"em": em, "texto": antes + depois}
    return None


def autorizacao(texto: str):
    """Data da assinatura de quem autoriza a contratação ou a despesa, ou em que o PNCP divulgou o ato que autoriza a contratação direta; ou None."""
    t = C.norm(texto)
    if m := _PNCP.search(t):
        return C.data_br(m[1])
    return _assinatura(t) if _AUTORIZO.search(t) else None


def _nomeia(ato: dict, ob: dict) -> bool:
    cnpj = re.sub(r"\D", "", str(ob.get("credor") or ""))
    if len(cnpj) == 14 and cnpj in re.sub(r"[./-]", "", ato["texto"]):
        return True
    nome = {w for w in re.findall(r"[a-z0-9]{4,}", C.norm(ob["nome"]))} - _GENERICO
    dela = nome & set(re.findall(r"[a-z0-9]{4,}", ato["texto"]))
    return len(dela) >= 2 or (len(nome) == 1 and dela == nome)


def julgar(atos: list[dict], autorizacoes: list, obs: list[dict]) -> dict | None:
    """{dias, grau, ato, obs} ou None. `obs` = OB pagas com numero, dia, valor, credor e nome."""
    if not atos:
        return None
    ato = min(atos, key=lambda a: a["em"])
    antes = sorted((o for o in obs if o["dia"] < ato["em"] and _nomeia(ato, o)), key=lambda o: o["dia"])
    if not antes or (dias := uteis(antes[0]["dia"], ato["em"])) < MINIMO_DIAS:
        return None
    return {"dias": dias, "grau": "medio" if dias > MAXIMO_FORTE or any(a <= antes[0]["dia"] for a in autorizacoes) else "forte", "ato": ato, "obs": antes}


def _ordem(d: dict) -> int:
    """Posição do documento na árvore (o manifesto traz `i` como número ou texto)."""
    return int(d["i"]) if str(d.get("i") or "").isdigit() else 10 ** 9


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    atos, auts, mudos = [], [], []
    for d in sel:
        if _FORA.search(str(d.get("titulo") or "")):
            continue
        t = C.ler(pasta, man, d, teto=20000) or ""
        if a := ler(t, C.processo(pasta.name).removeprefix("SEI-")):
            atos.append({**a, "doc": C.numero_doc(d), "i": _ordem(d)})
        elif a := autorizacao(t):
            auts.append(a)
        elif _TIT_ATO.search(str(d.get("titulo") or "")):
            mudos.append(_ordem(d))
    if atos and any(m < min(a["i"] for a in atos) for m in mudos):          # o primeiro ato pode ser esse, que o texto não deixa datar
        return [], {"processos_com_ratificacao_assinada": 0, "ato_anterior_sem_data": 1}
    return ([{"processo": C.processo(pasta.name), "atos": atos, "auts": auts}] if atos else []), {"processos_com_ratificacao_assinada": int(bool(atos))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    cob["processos_sem_ob"] = sum(1 for b in brutos if not obs.get(b["processo"]))
    achados = []
    for b in brutos:
        r = julgar(b["atos"], b["auts"], [{"numero": o["numero_ob"], "valor": float(o["valor"] or 0), "dia": d, "credor": o["credor"], "nome": o["nome_credor"] or ""}
                                          for o in obs.get(b["processo"]) or [] if (d := C.data_br(o["data_emissao"]))])
        if not r:
            continue
        soma, o1 = round(sum(o["valor"] for o in r["obs"]), 2), r["obs"][0]
        achados.append({
            "processo": b["processo"], "grau": r["grau"], "dias_uteis_depois_da_ob": r["dias"], "valor_antes_do_ato": soma,
            "prova": (f"{r['ato']['doc']}: contratação direta ratificada em {r['ato']['em']:%d/%m/%Y}; OB {', '.join(o['numero'] for o in r['obs'][:4])}, a primeira em "
                      f"{o1['dia']:%d/%m/%Y}, {r['dias']} dias úteis antes; R$ {C.fmt(soma)} pagos ao mesmo credor antes do ato"
                      + ("; há autorização anterior à OB ou o contrato já corria" if r["grau"] == "medio" else "; nenhuma autorização anterior à OB entre as peças lidas")),
            "porque": ("o ato que permite contratar sem licitação veio depois do pagamento. Inocentes não excluídas: ratificação anterior fora do arquivo, OB de contrato anterior do mesmo "
                       "credor, serviço por adesão. Prova a ordem das datas, não pagamento indevido"),
            "fonte": "ato de ratificação nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_ratificacao_assinada", 0), cob, achados, "data/sei_arquivo × SIAFE")
