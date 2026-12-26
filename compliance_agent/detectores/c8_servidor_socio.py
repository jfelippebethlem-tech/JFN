# -*- coding: utf-8 -*-
"""Detector C8 — agente público no QSA da contratada (conflito de interesses).

Fecha a lacuna `servidor_socio` do catálogo canônico, que estava `parcial` com a nota exata do
problema: *"folha × QSA em cruzamentos_intel, corroboração por fragmento de CPF — **fora do
REGISTRO**"*. A leitura existia e era boa; o que não existia era o grau de flag, a escalada e o
painel adversarial que só chegam a quem passa pelo pipeline de detector.

TRÊS SITUAÇÕES JURIDICAMENTE DISTINTAS, e tratá-las como uma só era o risco:

  1. **Impedimento do art. 9º** — o servidor é do PRÓPRIO órgão contratante. A Lei 14.133/2021
     art. 9º, I e §1º veda a participação de agente público do órgão na licitação, direta ou
     indiretamente. É vedação objetiva, COM OU SEM gerência: `teste_objetivo='violado'`. 24/12/2026: a varredura
     passava o CÓDIGO da UG e a comparação era com o NOME do órgão na folha — nunca casava, e este caso nunca saiu.
  2. **Vedação de gerência** — o servidor ADMINISTRA a empresa e o pagador é OUTRO órgão. Servidor civil do Executivo do
     RJ: Decreto-Lei 220/1975, art. 40, V, itens 1 e 2 (participar de diretoria, gerência ou administração de empresa
     contratante, ou fornecedora de qualquer órgão estadual). Não há vedação genérica de ter ou gerir empresa (PGE-RJ, visto
     de 30/09/2021 no Parecer 49/2021/CGE/ASSJUR). Lido no original em 24/12/2026; antes citava a Lei 8.112, que é federal.
     Militar e outros Poderes têm estatuto próprio. É ilícito funcional, não impedimento licitatório.
  3. **Mero quotista** — participação societária sem gerência pode ser LÍCITA. Tratá-la como as
     duas anteriores produziria acusação contra servidor que herdou cotas.

O CASAMENTO, e o detalhe que faz a diferença: as duas fontes mascaram o CPF em JANELAS
DIFERENTES — a RFB publica os dígitos D4–D9 (`***364817**`) e a folha de pagamento publica D3–D8
(`XX000057XXX`). O trecho comparável é D4–D8, cinco dígitos. Compará-los como se estivessem
alinhados descartaria como "homônimo" quase todo casamento verdadeiro. O detector recebe os
fragmentos já extraídos e aplica a mesma regra de `cruzamentos_intel.socio_servidor`, que já
acerta isso — aqui não se reimplementa nada, apenas se gradua.

Régua (âncoras no CÓDIGO):
  • mesmo órgão contratante ....................... 'critico' (1.0), teste_objetivo='violado'
  • idem, mas o último pagamento é ANTERIOR à 1ª folha em que o servidor aparece: 'forte' (conferir o ingresso)
  • idem, mas dirigente sem cota (instituto, cooperativa): 'forte'
  • aposentado antes do 1º pagamento .............. fora: não é agente do órgão (`inatividade.py`, prova no DOERJ)
  • aposentado depois do 1º pagamento ............. no máximo 'forte': conferir o vínculo na data do contrato
  • associação de apoio à escola .................. descartado (o professor preside por ofício)
  • gerência, órgão diverso ....................... 'forte'
  • quotista sem gerência, órgão diverso .......... 'medio'
  • casamento só por NOME (sem fragmento) ......... rebaixa um nível e declara
  • virou sócio depois do último pagamento ........ fora: não era dono quando o órgão pagou (QSA da Receita, 26/12/2026)
  • fragmento de CPF CONFLITANTE .................. descartado (homônimo)
  • sem lista de sócios ou de servidores ........... nao_avaliavel (INDISPONÍVEL ≠ 0)
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from typing import Any

from compliance_agent.detectores.base import Detector, ResultadoDetector, ancora

# Qualificações da RFB que caracterizam GERÊNCIA (não mero quotista).
_RX_GERENCIA = re.compile(r"ADMINISTRADOR|DIRETOR|PRESIDENTE|GERENTE|TITULAR|S[ÓO]CIO-ADMIN")
# Rebaixamento por falta de corroboração documental.
_MENOS_UM = {"critico": "forte", "forte": "medio", "medio": "fraco"}


def _norm(s: Any) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]+", " ", t)).strip()


def _frag(doc: Any) -> str:
    """Os 6 dígitos visíveis de um CPF mascarado; '' quando não é máscara de CPF."""
    d = re.sub(r"\D", "", str(doc or ""))
    return d if len(d) == 6 else ""


def casa_fragmento(frag_socio: str, frag_folha: str, fonte: str | None = None,
                   competencia: str | None = None) -> bool | None:
    """O fragmento do sócio (QSA, dígitos 4–9) confere com o da folha? `None` = não dá para decidir.

    A janela da folha VARIA POR FONTE (medido 13/11 e 19/11/2026 — `identidade_pessoa`): GESPERJ mostra
    4–9 (a mesma do QSA), DPRJ mostra 3–8. A versão anterior presumia 3–8 para toda folha e, no
    Executivo, comparava dígitos errados (descartava a pessoa certa como homônimo). Sem `fonte` aferida
    não há como alinhar — devolve None em vez de chutar a janela.
    """
    if not frag_socio or not frag_folha:
        return None
    from compliance_agent.identidade_pessoa import COMPATIVEL, INCOMPATIVEL, comparar_cpf, posicoes_folha, posicoes_qsa
    q = posicoes_qsa(f"***{frag_socio}**")
    f = posicoes_folha(f"XX{frag_folha}XXX", fonte, competencia)
    if not q or not f:
        return None
    r, _ = comparar_cpf(q, f)
    return True if r == COMPATIVEL else False if r == INCOMPATIVEL else None


def montar_ctx_servidores(con: sqlite3.Connection, nomes: list[str]) -> list[dict]:
    """Servidores da folha cujos nomes batem com os do QSA — no formato que o C8 consome."""
    alvo = {_norm(n) for n in nomes if _norm(n)}
    if not alvo:
        return []
    try:
        linhas = con.execute(
            "SELECT nome, cpf, orgao_nome, cargo, vinculo, fonte, competencia FROM registros_folha "
            "WHERE COALESCE(nome,'') <> ''").fetchall()
    except sqlite3.OperationalError:
        return []
    return [{"nome": r[0], "cpf": r[1], "orgao": r[2], "cargo": r[3], "vinculo": r[4],
             "fonte": r[5], "competencia": r[6]} for r in linhas if _norm(r[0]) in alvo]


def _mesmo_orgao(contratante: str, servidor: dict) -> bool:
    """`contratante` é o código da UG (varredura) ou o nome do órgão; o código vai pelo mapa órgão→UG do `socio_na_folha`."""
    if not contratante:
        return False
    if contratante.isdigit():
        from compliance_agent.socio_na_folha import ugs_do_vinculo
        return contratante in ugs_do_vinculo(servidor.get("orgao") or "", servidor.get("fonte") or "")
    return contratante == _norm(servidor.get("orgao"))

_MUITOS_SOCIOS = 20      # empresas de médicos que têm de 24 a 148 sócios (medido em 24/12/2026)
_DL_220 = ("Decreto-Lei RJ 220/1975, art. 40, V, 1 e 2 (servidor civil não participa de diretoria, gerência ou administração de "
           "empresa contratante ou fornecedora de órgão estadual)")


def _estatuto_rj(servidor: dict) -> bool:
    """Servidor civil estatutário do Executivo estadual: é a quem o Decreto-Lei 220/1975 se aplica."""
    return (servidor.get("fonte") == "gesperj_estado"
            and _norm(servidor.get("vinculo")) in ("EFETIVO", "CONCURSO PUBLICO", "CARGO COMISSAO")
            and not re.search(r"\b[PB]M\b", _norm(servidor.get("cargo"))))


class C8ServidorSocio(Detector):
    """Detector C8 — agente público no quadro societário da contratada."""

    id = "C8"
    nome = "Servidor público no QSA da contratada"
    familia = "perfil"

    def avaliar(self, contexto: dict) -> ResultadoDetector:
        processo = str(contexto.get("processo") or contexto.get("id") or "?")
        res = self._novo(processo, status="nao_avaliavel")

        socios = contexto.get("socios")
        servidores = contexto.get("servidores")
        if not socios or servidores is None:
            res.motivo_refutacao = (
                "nao_avaliavel: sem QSA da contratada ou sem lista de servidores "
                "(INDISPONÍVEL ≠ 0) — usar montar_ctx_servidores antes")
            return res

        orgao_contratante = _norm(contexto.get("orgao_contratante"))
        ultimo_pagamento = str((contexto.get("pagamentos") or {}).get("ultima_data") or "")[:7]
        primeiro_pagamento = str((contexto.get("pagamentos") or {}).get("primeira_data") or "")[:10]
        por_nome: dict[str, list[dict]] = {}
        for s in servidores:
            por_nome.setdefault(_norm(s.get("nome")), []).append(s)

        achados, homonimos, so_nome, aposentados, entrou_depois = [], 0, 0, 0, 0
        pago_ate = str((contexto.get("pagamentos") or {}).get("ultima_data") or "")[:10]
        for socio in socios:
            nome = _norm(socio.get("nome") or socio.get("nome_socio"))
            cands = por_nome.get(nome)
            if not nome or not cands:
                continue
            frag_s = _frag(socio.get("doc") or socio.get("cpf") or socio.get("doc_socio"))
            escolhido, corroborado, conflitou = None, False, False
            cands = sorted(cands, key=lambda c: not _mesmo_orgao(orgao_contratante, c))   # dois vínculos: vale o do órgão
            for c in cands:
                bate = casa_fragmento(frag_s, _frag(c.get("cpf")), c.get("fonte"), c.get("competencia"))
                if bate is True:
                    escolhido, corroborado = c, True
                    break
                if bate is False:
                    conflitou = True
                elif escolhido is None:
                    escolhido = c            # só o nome — vale, mas rebaixado
            if escolhido is None:
                # todos os candidatos têm fragmento e TODOS conflitam ⇒ homônimo, não achado
                if conflitou:
                    homonimos += 1
                continue
            if not corroborado:
                # 19/11/2026 (dono: "homônimos têm que ser desmistificados através de outros dados"):
                # par SÓ-POR-NOME não é achado — fica contado como indeterminado, com o dado que falta.
                so_nome += 1
                continue
            aposentado = escolhido.get("aposentado") or {}
            if aposentado and primeiro_pagamento >= aposentado["desde"]:
                aposentados += 1
                continue
            if pago_ate and str(socio.get("entrada") or "") > pago_ate:
                entrou_depois += 1
                continue
            achados.append({
                "aposentado": aposentado.get("prova"),
                "socio": socio.get("nome") or socio.get("nome_socio"),
                "qualificacao": socio.get("qualificacao") or socio.get("qualificacao_txt") or "",
                "gerencia": bool(_RX_GERENCIA.search(
                    _norm(socio.get("qualificacao") or socio.get("qualificacao_txt")))),
                "orgao_servidor": escolhido.get("orgao") or "",
                "cargo": escolhido.get("cargo") or "", "vinculo": escolhido.get("vinculo") or "",
                "direcao": bool(re.search(r"\b(DIRETOR|SUPERINTENDENTE|COORDENADOR|PRESIDENTE|SECRETARIO)\b",
                                          _norm(escolhido.get("cargo")))),
                "estatuto_rj": _estatuto_rj(escolhido),
                "corroborado_por_cpf": corroborado,
                "mesmo_orgao": _mesmo_orgao(orgao_contratante, escolhido),
                "na_folha_desde": str(escolhido.get("desde") or "")[:7],
            })

        res.valores = {"n_socios": len(socios), "n_achados": len(achados),
                       "n_do_orgao": sum(a["mesmo_orgao"] for a in achados),
                       "homonimos_descartados": homonimos, "indeterminados_so_nome": so_nome,
                       "aposentados_antes_do_pagamento": aposentados,
                       "socios_depois_do_ultimo_pagamento": entrou_depois,
                       "orgao_contratante_informado": bool(orgao_contratante)}

        if not achados and so_nome:
            res.status = "nao_avaliavel"
            res.motivo_refutacao = (
                f"nao_avaliavel: {so_nome} sócio(s) com o MESMO NOME de servidor, mas sem CPF comparável "
                "(a folha da fonte não publica CPF ou o QSA não traz o fragmento) — homônimo não "
                "desambiguado não é achado")
            return res
        if not achados:
            res.status = "descartado"
            res.motivo_refutacao = (
                f"{aposentados} sócio(s) na folha já estavam aposentados antes do primeiro pagamento: não são agentes do "
                "órgão" if aposentados else
                f"{entrou_depois} servidor(es) entraram na sociedade depois do último pagamento ({pago_ate})" if entrou_depois else
                f"nenhum sócio consta na folha ({homonimos} homônimo(s) descartado(s) por "
                "fragmento de CPF conflitante)" if homonimos else
                "nenhum sócio da contratada consta nas folhas de pagamento coletadas")
            return res

        from compliance_agent.socio_na_folha import entidade_nao_comercial
        if entidade_nao_comercial(contexto.get("empresa")) and all(
                a["mesmo_orgao"] and re.search("EDUCACAO|ESCOLA", _norm(a["orgao_servidor"])) for a in achados):
            res.status = "descartado"
            res.motivo_refutacao = ("associação de apoio à escola: o professor a preside por ofício, não como dono de "
                                    "fornecedor")
            return res

        # o mais grave manda: art. 9º primeiro, depois quem dirige (o órgão ou a empresa), depois corroboração
        achados.sort(key=lambda a: (not a["mesmo_orgao"], bool(a["aposentado"]), not (a["direcao"] or a["gerencia"]),
                                    not a["corroborado_por_cpf"]))
        a = achados[0]
        antes_da_folha = bool(ultimo_pagamento and a["na_folha_desde"] and ultimo_pagamento < a["na_folha_desde"])
        dono = bool(re.search("SOCIO|TITULAR|EMPRESARIO", _norm(a["qualificacao"])))
        impedido = a["mesmo_orgao"] and dono and not antes_da_folha and not a["aposentado"]
        if a["mesmo_orgao"]:
            muitos_socios = len(socios) >= _MUITOS_SOCIOS and not a["direcao"] and not a["gerencia"]
            nivel = "critico" if impedido and not muitos_socios else "forte"
            fundamento = ("Lei 14.133/2021 art. 9º, §1º (agente público do órgão contratante, com ou sem gerência); "
                           "contrato regido pela Lei 8.666/1993: art. 9º, III")
            if a["gerencia"] and a["estatuto_rj"]:
                fundamento += f"; {_DL_220}"
            if muitos_socios:
                fundamento += (f"; a empresa tem {len(socios)} sócios: é profissional que presta serviço como cotista, sem gerência "
                               "nem direção no órgão. O que apurar é o conjunto: quantos empregados do órgão trabalham também "
                               "pela empresa que ele paga")
            if not dono:
                fundamento += "; é dirigente, sem cota declarada: conferir a natureza da entidade e o papel dele nela"
            if antes_da_folha:
                fundamento += (f"; o último pagamento ({ultimo_pagamento}) é anterior à primeira folha coletada em que ele "
                               f"aparece ({a['na_folha_desde']}): conferir a data de ingresso")
            if a["aposentado"]:
                fundamento += f"; {a['aposentado']}: conferir se ainda estava na ativa na data do contrato"
            elif not antes_da_folha:
                fundamento += (f". A folha coletada começa em {a['na_folha_desde'] or 'data não informada'}: conferir o vínculo e a "
                               "cota na data do contrato")
        elif a["gerencia"]:
            nivel = "forte"
            fundamento = _DL_220 if a["estatuto_rj"] else ("gerência de empresa paga pelo Estado: conferir a vedação no "
                                                           "estatuto próprio da carreira ou do Poder")
        else:
            nivel = "medio"
            fundamento = ("participação societária SEM gerência e em órgão diverso — pode ser "
                          "lícita; apurar impedimento concreto")

        if not a["corroborado_por_cpf"]:
            nivel = _MENOS_UM.get(nivel, nivel)

        res.score = ancora(nivel)
        res.status = "confirmado"
        # Só o impedimento do art. 9º é teste objetivo; gerência e quotista exigem apuração.
        res.valores["teste_objetivo"] = "violado" if impedido and a["corroborado_por_cpf"] else "nao_aferivel"
        res.evidencia = [(
            f"{a['socio']} consta no QSA como '{a['qualificacao'] or 'sócio'}' e na folha de "
            f"{a['orgao_servidor'] or 'órgão não identificado'} como {a['cargo'] or 'servidor'} "
            f"({a['vinculo'] or 'vínculo não declarado'}) — {fundamento}. Casamento "
            + ("corroborado por fragmento de CPF (janelas D4–D8)."
               if a["corroborado_por_cpf"] else
               "APENAS POR NOME, sem fragmento de CPF para corroborar: grau rebaixado um nível, "
               "conferir CPF completo antes de qualquer imputação.")
        )]
        if len(achados) > 1:
            res.evidencia.append(f"Outros {len(achados) - 1} sócio(s) da contratada também "
                                 "constam em folha pública.")
        return res
