# -*- coding: utf-8 -*-
"""P3 · SOBREPREÇO NA ESTIMATIVA DE REFERÊNCIA (spec V2 do dono, §2/P3).

WRAPPER, não reimplementação. Reusa `precos_extract.sobrepreco_interno(registros)` — que compara o MESMO item
entre contratos/órgãos (chave = descrição normalizada) e flagga quando o maior preço unitário é ≥ 2× o menor
(a mesma coisa custou o dobro+ em outro lugar). A lógica de comparação/normalização fica no módulo reusado;
aqui só ADAPTAMOS ao schema fixo (spec §1.4), convertendo a MAGNITUDE do desvio em ÂNCORA (spec §1.2):

  REGRA DE ÂNCORA (código, nunca prompt) — distância do maior preço até a MEDIANA do mesmo item (TCU 1.065/2024-Plenário: o parâmetro é
  o preço de mercado, não a proposta de outro licitante; Lei 14.133/2021, art. 23, §1º):
    • ≥ 3 vezes a mediana   → 'forte'
    • ≥ 2 vezes             → 'medio'
    • ≥ 1,5 vez             → 'fraco'
    • abaixo disso          → descartado (só há um preço baixo destoando: em geral erro de unidade ou de cadastro)
  Até 24/12/2026 partia da razão maior ÷ menor, com a mediana só de freio. Medido em 160 itens com CATMAT e unidade iguais: 11 deixaram
  de pontuar (verdura de R$ 1,10 a R$ 6,39 com mediana R$ 5,20) e 2 subiram (escova a 2,4 vezes a mediana).

HONESTIDADE JFN (regra dura do spec P3): "Item inovador SEM referência → marcar 'sem_referencial', NÃO pontuar
sobrepreço sem base." Aqui: amostras insuficientes (`sobrepreco_interno` exige ≥ min_amostras p/ comparar) ⇒
`nao_avaliavel` honesto (campo ausente ≠ 0), e o detector NÃO inventa desvio. FALSOS POSITIVOS do spec: urgência
real / lote pequeno / logística difícil (interior, ilha) encarecem LEGITIMAMENTE — a exculpatória adversarial
recebe essas hipóteses; só sobrevive o que passa.

Família "preco" (peso 0.8, §7.2)."""
from __future__ import annotations

from compliance_agent.detectores.base import Detector, ResultadoDetector, ancora


def _nivel(razao: float, pct_vs_mediana: float | None = None) -> str | None:
    """Nível pela distância até a mediana (`pct` = quanto o maior preço a supera, em %). Sem mediana, vale a razão maior ÷ menor."""
    if pct_vs_mediana is None:
        return "forte" if razao >= 4.0 else "medio" if razao >= 3.0 else "fraco"
    return "forte" if pct_vs_mediana >= 200 else "medio" if pct_vs_mediana >= 100 else "fraco" if pct_vs_mediana >= 50 else None


class P3Sobrepreco(Detector):
    """Detector P3 — sobrepreço interno (mesmo item ≥2× entre órgãos), via `precos_extract.sobrepreco_interno`.

    `avaliar(contexto)` espera (entrada = item/contrato — um conjunto de registros do MESMO item entre órgãos):
      contexto["processo"] (ou ["item"], ["contrato"]): id do item/contrato avaliado.
      contexto["registros"]: list[dict] [{descricao, preco_unitario, ref, orgao?}] — os preços do item em
          vários contratos/órgãos (a base de comparação). É o que `sobrepreco_interno` consome.
      contexto["achados"] (opcional): retorno pré-computado de `sobrepreco_interno(registros)` (p/ teste/cache).
      contexto["min_amostras"] (opcional int, default 3): mínimo p/ comparar (sem isso → sem_referencial).

    Honesto: sem registros suficientes p/ comparar o mesmo item ⇒ `nao_avaliavel` ('sem_referencial'), nunca 0."""

    id = "P3"
    nome = "Sobrepreço na estimativa (interno, mesmo item entre órgãos)"
    familia = "preco"

    def avaliar(self, contexto: dict) -> ResultadoDetector:
        processo = str(contexto.get("processo") or contexto.get("item") or contexto.get("contrato")
                       or contexto.get("id") or "?")
        res = self._novo(processo, status="nao_avaliavel")
        min_amostras = int(contexto.get("min_amostras") or 3)

        achados = contexto.get("achados")
        if achados is None:
            registros = contexto.get("registros") or []
            if not registros:
                res.motivo_refutacao = ("nao_avaliavel: sem registros de preço p/ comparar (sem_referencial) — "
                                        "item sem referência NÃO pontua sobrepreço (regra dura do spec P3). "
                                        "FALTA: ≥3 preços homologados do mesmo item em outros certames · "
                                        "FONTE: pncp_resultado (item_descricao/CATMAT) ou Painel de "
                                        "Preços — base de preços ainda não montada")
                res.valores = {"n_registros": 0}
                return res
            try:
                from compliance_agent.precos_extract import sobrepreco_interno
                achados = sobrepreco_interno(registros, min_amostras=min_amostras)
            except Exception as e:  # noqa: BLE001 — módulo de preços indisponível: honesto, não 0
                res.motivo_refutacao = f"nao_avaliavel: sobrepreco_interno indisponível ({str(e)[:60]})"
                return res

        if not achados:
            # ou amostra < min_amostras (sem referencial), ou nenhum item com razão ≥ 2× → honestamente:
            # se havia registros mas nenhum item alcançou min_amostras, é sem_referencial (nao_avaliavel);
            # se havia comparação suficiente mas nada ≥2×, é descartado. Distinguimos pelo nº de registros.
            registros = contexto.get("registros") or []
            from collections import Counter
            from compliance_agent.precos_extract import _norm  # normalização do próprio módulo reusado
            cnt = Counter(_norm(r.get("descricao", "")) for r in registros if r.get("preco_unitario"))
            tem_item_comparavel = any(v >= min_amostras for v in cnt.values())
            if not tem_item_comparavel:
                res.status = "nao_avaliavel"
                res.motivo_refutacao = (f"nao_avaliavel: nenhum item com ≥ {min_amostras} amostras p/ comparar "
                                        "(sem_referencial) — não se pontua sobrepreço sem base (spec P3)")
            else:
                res.status = "descartado"
                res.motivo_refutacao = "itens comparados sem dispersão relevante (nenhum ≥ 2× entre órgãos)"
                res.explicacao_inocente = "preços do mesmo item homogêneos entre órgãos — sem indício de sobrepreço"
            res.valores = {"n_registros": len(registros), "itens_comparaveis": tem_item_comparavel}
            return res

        # achado principal = o que mais se afasta da mediana (`sobrepreco_interno` ordena pela razão maior ÷ menor)
        top = max(achados, key=lambda a: float(a.get("sobrepreco_pct_vs_mediana") or 0.0))
        razao = float(top.get("razao_max_min") or 0.0)
        pct_med = top.get("sobrepreco_pct_vs_mediana")
        nivel = _nivel(razao, None if pct_med is None else float(pct_med))
        if nivel is None:
            res.status = "descartado"
            res.motivo_refutacao = (f"o maior preço supera a mediana em só {pct_med}%: a diferença de {razao}× vem de um preço baixo "
                                    "destoando (erro de unidade ou de cadastro), não de sobrepreço")
        else:
            res.score = ancora(nivel)
            res.status = "confirmado"
            res.motivo_refutacao = (f"sobrepreço interno: maior preço {pct_med}% acima da mediana do item" if pct_med is not None
                                    else f"sobrepreço interno: item custou {razao}× entre órgãos") + f" → âncora {nivel}"
        res.valores = {
            "n_itens_flagrados": len(achados),
            "item": top.get("item"),
            "razao_max_min": razao,
            "min": top.get("min"),
            "max": top.get("max"),
            "mediana": top.get("mediana"),
            "sobrepreco_pct_vs_mediana": top.get("sobrepreco_pct_vs_mediana"),
            "n_amostras": top.get("n"),
        }

        caro, barato = top.get("mais_caro") or {}, top.get("mais_barato") or {}
        res.add_evidencia(
            fonte="precos_extract.sobrepreco_interno",
            trecho=(f"item '{top.get('item')}' ({top.get('n')} amostras): R$ {top.get('min')} "
                    f"(órgão {barato.get('orgao') or '?'}, ref {barato.get('ref') or '?'}) vs "
                    f"R$ {top.get('max')} (órgão {caro.get('orgao') or '?'}, ref {caro.get('ref') or '?'}) "
                    f"= {razao}× (mediana R$ {top.get('mediana')}; "
                    f"+{top.get('sobrepreco_pct_vs_mediana')}% vs mediana)"),
        )
        res.explicacao_inocente = ("FALSOS POSITIVOS a descartar (spec P3): urgência real, lote pequeno ou "
                                   "logística difícil (interior, ilha) encarecem legitimamente — ajustar a "
                                   "referência por essas condições antes de imputar sobrepreço; inflação setorial "
                                   "aguda exige comparação no mesmo trimestre.")
        return res
