#!/usr/bin/env python3
"""
FICHA SEI — extrai do texto cru de um processo SEI APENAS o que é relevante p/ auditoria/compliance,
via LLM, devolvendo um JSON compacto. Resolve 2 coisas:
  (1) STORAGE: guardar a ficha (~500 chars) em vez do texto cru (12 mil chars) — ~20× menor.
  (2) RELEVÂNCIA: nem todo doc do SEI importa (capa/despacho/trâmite); a ficha marca `relevante`.

Modo COMPARA: roda a MESMA extração com um modelo BARATO (grátis-ish) e um MELHOR e compara
(campos preenchidos, tamanho, tempo, concordância) — para decidir qual usar no sweep.

⚠️ ISOLAMENTO DE QUALIDADE (diretriz do dono — qualidade TOTAL do projeto):
  • O stepfun:free (modelo grátis, fraco) é usado SÓ pela MECÂNICA do sweep do SEI (`tools/sei_sweep.py`):
    triagem em massa → uma FICHA-ÍNDICE compacta por processo (achar/priorizar + poupar storage).
  • A FICHA é ÍNDICE/TRIAGEM, NUNCA a análise final. Os PRODUTOS (/relatorio, /orgao, parecer Lex e
    qualquer ANÁLISE do conteúdo SEI) usam IA FORTE (gemini, via `direcionamento_cerebro.gerar_gemini`/
    `gerar_sync`) — ex.: `lex.analise_discursiva`. NÃO ligar a ficha do stepfun no parecer como análise.
  • PERÍCIA NA FICHA (`pericia_contabil`/`pericia_juridica`): a ficha agora carrega uma PERÍCIA DE TRIAGEM
    contábil + jurídica em TODO processo (pedido do dono: "perícia em todos os processos sweepados"). É
    INDICADOR INTERNO de triagem (indício≠acusação, presunção de regularidade) — NÃO a perícia definitiva:
    a perícia AUTORITATIVA continua sendo a camada gemini dos produtos (Lex/relatório). O sweep dá a 1ª
    passada forense em 100% dos processos; o gemini aprofunda os relevantes. NÃO surfar a perícia do
    stepfun como parecer final.
  • Regra: stepfun = coletar/indexar/triar (volume, grátis); gemini = analisar/entregar (qualidade impecável).

Uso:
    PYTHONPATH=. .venv/bin/python -m tools.sei_ficha --comparar --n 10
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import glob
import json
import os
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
CACHE = REPO / "data" / "sei_cache"

MODELO_BARATO = "gemini-2.5-flash-lite"   # grátis-ish (free tier generoso); proxy do "sem limite"
MODELO_MELHOR = "gemini-2.5-flash"        # melhor

_SIST = ("Você é analista de auditoria de contratação pública (controle externo, TCE-RJ). "
         "Extraia do texto de um processo SEI-RJ APENAS o que importa para auditoria. "
         "INVENTARIE os DOCUMENTOS-CHAVE presentes (no MÍNIMO: edital, concorrência, termo de referência, "
         "contrato, parecer jurídico, ETP/DFD, pesquisa de preços, despachos, atas, aditivos, notas de empenho, "
         "ANEXOS instrutivos) e quaisquer OUTROS relevantes — cada um com seu ponto/trecho relevante. "
         "Produza ainda uma ANÁLISE raciocinada de auditoria (campo 'analise', 2-4 frases: o que chama atenção, "
         "por quê, e o que VERIFICAR) e um 'nivel_risco' (baixo/medio/alto). Ambos são INDICADORES INTERNOS: "
         "indício ≠ acusação, vale a presunção de regularidade — aponte o que conferir, NUNCA acuse. "
         "Capture a SITUAÇÃO PROCESSUAL AUTORITATIVA ('situacao') SÓ quando o texto a declarar EXPLICITAMENTE — "
         "termo de encerramento/conclusão, despacho de arquivamento, ou andamento que diga o estado: use "
         "'arquivado', 'concluido' ou 'em andamento'. Se o texto NÃO declarar o estado, deixe \"\" (NUNCA "
         "deduza encerramento por ausência de movimentação — só sinal explícito). "
         "PERÍCIA (SEMPRE as DUAS — indicadores internos de TRIAGEM, indício ≠ acusação, presunção de "
         "regularidade; aponte o que VERIFICAR, NUNCA acuse): "
         "(A) 'pericia_contabil' — confronte valores e execução financeira: empenho ≠ liquidação ≠ OB (só a "
         "Ordem Bancária é PAGAMENTO; NUNCA trate empenho como 'pago'); aponte indícios de sobrepreço, "
         "fracionamento de despesa, duplicidade por competência, aditivo além do limite legal, reajuste/"
         "repactuação indevidos; INDISPONÍVEL ≠ 0 (dado ausente ≠ valor zero). "
         "(B) 'pericia_juridica' — adequação da modalidade e do fundamento à Lei 14.133/2021 (ou 8.666/93 se "
         "for o regime): dispensa/inexigibilidade (arts. 74/75) bem fundamentada?, presença de ETP/DFD/TR/"
         "parecer jurídico/pesquisa de preços, habilitação, publicidade e prazos; cite o ARTIGO no achado. "
         "Cada perícia: 'achados' (lista curta), 'verificar' (o que conferir), 'conclusao' (1-2 frases). "
         "Anote em 'duvidas' as DÚVIDAS ABERTAS da perícia — o que NÃO foi possível determinar e POR QUÊ "
         "(dado ausente no trecho, fonte externa necessária): elas alimentam o aprendizado contínuo. "
         "Sem dado no texto = [] / \"\". "
         "REGRAS: (1) factual — NUNCA invente; campo sem dado no texto = \"\" ou []. "
         "(2) 'resumo' no MÁXIMO 2 frases; 'analise' 2-4 frases; cada 'ponto' 1 frase; sem repetir. "
         "(3) RASTREABILIDADE (essencial p/ o laudo): o texto vem rotulado por linhas '=== DOCUMENTO: <título/nº> ==='. "
         "Em CADA documento registre 'doc_ref' (o título/nº de origem, copiado do cabeçalho) e 'trecho' = CITAÇÃO "
         "VERBATIM copiada LITERAL do texto (entre aspas, NUNCA parafraseada). Em CADA red_flag, PREFIXE a fonte no "
         "formato [Doc: <ref> — \"trecho literal\"]. Sem citação literal possível = trecho \"\". "
         "(4) Responda SOMENTE o objeto JSON (começa com { e termina com }), SEM texto antes/depois, SEM ```.")

_CAMPOS = ('{"objeto": "o que se contrata (1 frase)", "modalidade": "pregão/dispensa/inexigibilidade/adesão a ata/... ou \\"\\"", '
           '"fundamento_legal": "artigo/lei citados ou \\"\\"", "valores": ["R$ ..."], "cnpjs": ["..."], '
           '"partes": ["órgãos/empresas"], "datas": ["..."], '
           '"documentos": [{"tipo": "edital|concorrência|termo de referência|contrato|parecer jurídico|ETP|DFD|'
           'pesquisa de preços|despacho|ata|aditivo|nota de empenho|anexo instrutivo|outro", '
           '"ponto": "ponto relevante p/ auditoria (1 frase)", "doc_ref": "título/nº do DOCUMENTO de origem (do cabeçalho === DOCUMENTO: ... ===)", "trecho": "CITAÇÃO VERBATIM copiada LITERAL do documento entre aspas (NÃO parafraseie)"}], '
           '"red_flags": ["indício a verificar PREFIXADO pela fonte: [Doc: titulo/nº — \\"trecho verbatim\\"] o indício"], '
           '"nivel_risco": "baixo|medio|alto", '
           '"situacao": "arquivado|concluido|em andamento|\\"\\" (SÓ se o texto declarar explicitamente; senão \\"\\")", '
           '"analise": "análise raciocinada p/ auditoria (2-4 frases): o que chama atenção, por quê, e o que verificar", '
           '"pericia_contabil": {"achados": ["indício contábil a verificar"], "verificar": ["o que conferir (NF/planilha de custos/OB paga)"], "conclusao": "1-2 frases (empenho≠liquidação≠OB; OB=pago; INDISPONÍVEL≠0)"}, '
           '"pericia_juridica": {"achados": ["vício/indício + artigo (Lei 14.133/2021 ou 8.666/93)"], "verificar": ["o que conferir no processo"], "conclusao": "1-2 frases (presunção de regularidade)"}, '
           '"duvidas": ["dúvida aberta da perícia: o que não deu p/ determinar e por quê"], '
           '"relevante": true, "resumo": "1-2 frases do que importa p/ auditoria"}')

# FEW-SHOT: 1 exemplo input→ficha ideal "ensina" o modelo fraco (formato + profundidade esperada).
_EXEMPLO_TXT = ("=== DOCUMENTO: Termo de Referência (doc 0012345) ===\n"
                "Adesão à ata de registro de preços do Pregão Eletrônico 045/2021 da Fundação Saúde do ERJ para "
                "aquisição de cateter venoso central, demanda da Diretoria-Geral de Saúde do CBMERJ, valor estimado "
                "R$ 17.156,00. Fornecedor: MEDLINE COMERCIAL LTDA, CNPJ 12.345.678/0001-90.\n\n"
                "=== DOCUMENTO: Parecer Jurídico (doc 0012346) ===\n"
                "Opina pela legalidade da adesão à ata do Pregão 045/2021.")
_EXEMPLO_FICHA = ('{"objeto": "Aquisição de cateter venoso central (insumo de saúde) p/ a Diretoria-Geral de Saúde do CBMERJ", '
                  '"modalidade": "adesão a ata de registro de preços (Pregão 045/2021)", "fundamento_legal": "", '
                  '"valores": ["R$ 17.156,00"], "cnpjs": ["12.345.678/0001-90"], '
                  '"partes": ["CBMERJ", "Fundação Saúde do ERJ", "MEDLINE COMERCIAL LTDA"], "datas": [], '
                  '"documentos": [{"tipo": "termo de referência", "ponto": "especifica cateter venoso central, qtd e marca", "doc_ref": "Termo de Referência (doc 0012345)", "trecho": "aquisição de cateter venoso central... valor estimado R$ 17.156,00"}, '
                  '{"tipo": "parecer jurídico", "ponto": "opina pela legalidade da adesão à ata", "doc_ref": "Parecer Jurídico (doc 0012346)", "trecho": "Opina pela legalidade da adesão à ata do Pregão 045/2021"}], '
                  '"red_flags": ["[Doc: Termo de Referência (doc 0012345) — \\"Adesão à ata de registro de preços do Pregão Eletrônico 045/2021 da Fundação Saúde\\"] adesão a ata de outro órgão — verificar vantajosidade (art. 86 Lei 14.133)"], '
                  '"nivel_risco": "baixo", '
                  '"situacao": "", '
                  '"analise": "Adesão a ata de RP de outro órgão (carona) para insumo de saúde de baixo valor, com parecer opinando pela legalidade. Risco baixo, mas convém conferir a vantajosidade do preço da carona ante o mercado (art. 86 Lei 14.133) e a real necessidade da demanda do CBMERJ.", '
                  '"pericia_contabil": {"achados": ["valor estimado R$ 17.156,00 sem planilha de custos/pesquisa de preços no trecho — base do preço não demonstrada"], "verificar": ["pesquisa de preços que lastreou o estimado", "se houve empenho/liquidação/OB (despesa executada) ou apenas estimativa"], "conclusao": "Baixo valor; não há evidência de PAGAMENTO (OB) no trecho — é estimativa, não despesa liquidada. Conferir a pesquisa de preços que sustenta o R$ 17.156,00."}, '
                  '"pericia_juridica": {"achados": ["adesão a ata de RP de outro órgão (carona) — exige demonstração de vantajosidade (art. 86, Lei 14.133/2021)"], "verificar": ["justificativa de vantajosidade da adesão", "anuência do órgão gerenciador e respeito ao limite de caronas"], "conclusao": "Carona admissível, porém condicionada à vantajosidade do art. 86; parecer opina pela legalidade. Conferir a fundamentação da vantajosidade."}, '
                  '"duvidas": ["o trecho não traz o valor efetivamente PAGO (OB) nem a pesquisa de preços que lastreia o estimado — execução financeira e vantajosidade ficam em aberto"], '
                  '"relevante": true, "resumo": "Adesão a ata de RP p/ cateter ao CBMERJ, R$ 17.156,00. Verificar vantajosidade da carona."}')


def _carregar_env_completo():
    from compliance_agent.envfile import carregar_env
    carregar_env()
    h = Path.home() / ".hermes" / ".env"
    if h.exists():
        for ln in h.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in ln and ln.split("=", 1)[0].strip().startswith(("GEMINI", "GOOGLE")):
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


# Tamanho do trecho enviado ao LLM. Payloads grandes (>~5k) fazem o GATEWAY do nous cortar (502/503 =
# timeout upstream, NÃO o servidor caindo). 4500 fica ABAIXO do teto e dá mais lastro p/ a perícia
# contábil/jurídica (valores, fundamento e execução nem sempre estão só no começo do docket).
_MAX_TXT = int(os.environ.get("SEI_FICHA_MAX_TXT", "4500"))

# Teto de tokens da RESPOSTA dos modelos de raciocínio (stepfun/cerebras): precisa caber o `reasoning`
# (em volume) + o JSON final. 4000 e depois 8000 ficaram curtos: medido em SEI-030001/109183/2024 (31/07/26),
# o teto de 8000 dava finish_reason='length' com `content` VAZIO (26k chars de raciocínio, JSON nunca começa)
# — 100% de falha no re-fichador. Com 16k/20k/32k o modelo fecha em 11.184/11.289/13.963 tokens de completion.
# 20000 é o mesmo teto já provado em `sei_propostas_sweep` (SWEEP_PROPOSTAS_MAX_TOKENS). Env-tunável.
_MAX_TOKENS = int(os.environ.get("SEI_FICHA_MAX_TOKENS", "20000"))


# Loop de aprendizado: as lições de perícia (memoria 'metodo', chave 'pericia:*') geradas pelo
# tools/pericia_aprendizado.py são REINJETADAS aqui. Best-effort + cacheado por processo (não pesa no
# volume; cada run de cron reimporta o módulo → pega as lições mais recentes). Falha = perícia segue sem.
_APREND_CACHE: str | None = None


def _aprendizados_pericia() -> str:
    global _APREND_CACHE
    if _APREND_CACHE is not None:
        return _APREND_CACHE
    txt = ""
    try:
        from compliance_agent.llm.memoria import lembrar
        regras = lembrar("metodo", chave="pericia", min_confianca=0.0)
        if regras:
            txt = ("\n\nLIÇÕES DE PERÍCIA ACUMULADAS (aplique — vêm de dúvidas/erros de perícias passadas):\n"
                   + "\n".join(f"- {(r.get('valor') or '')[:240]}" for r in regras[:16]))
    except Exception:
        txt = ""
    _APREND_CACHE = txt
    return txt


def _prompt(texto: str) -> list[dict]:
    # ENSINAR (few-shot): mostra 1 par TEXTO→FICHA ideal antes de pedir o real. Vira o jogo p/ modelo fraco.
    p = (f"Formato da FICHA (JSON):\n{_CAMPOS}\n\n"
         f"=== EXEMPLO ===\nTEXTO:\n{_EXEMPLO_TXT}\nFICHA:\n{_EXEMPLO_FICHA}\n\n"
         f"=== AGORA (mesmo formato) ===\nTEXTO:\n{(texto or '')[:_MAX_TXT]}\nFICHA:")
    return [{"role": "system", "content": _SIST + _aprendizados_pericia()}, {"role": "user", "content": p}]


_AUTH = Path.home() / ".hermes" / "auth.json"


def _refresh_nous_se_preciso() -> None:
    """Renova o token nous se expirado/perto (sweep roda 'aos poucos', token dura 15min). Rotaciona o
    refresh_token e PERSISTE atomicamente (senão reuse-detection revoga a sessão). Best-effort/silencioso."""
    try:
        import httpx
        d = json.loads(_AUTH.read_text(encoding="utf-8"))
        n = (d.get("providers") or {}).get("nous") or {}
        exp = n.get("expires_at")
        if exp and n.get("access_token"):  # só pula refresh se JÁ HÁ token válido (vazio → refaz, mesmo standalone)
            import datetime as _dt
            resta = (_dt.datetime.fromisoformat(exp) - _dt.datetime.now(_dt.timezone.utc)).total_seconds()
            if resta > 90:
                return  # ainda válido
        rt = n.get("refresh_token")
        if not rt:
            return
        r = httpx.post(f"{n.get('portal_base_url', 'https://portal.nousresearch.com')}/api/oauth/token",
                       data={"grant_type": "refresh_token", "client_id": n.get("client_id", "hermes-cli"),
                             "refresh_token": rt},
                       headers={"Accept": "application/json", "x-nous-refresh-token": rt}, timeout=30)
        if r.status_code != 200:
            return
        import datetime as _dt
        j = r.json()
        n["access_token"] = j.get("access_token", n.get("access_token"))
        if j.get("refresh_token"):
            n["refresh_token"] = j["refresh_token"]  # ROTACIONADO — persistir
        n["expires_at"] = (_dt.datetime.now(_dt.timezone.utc)
                           + _dt.timedelta(seconds=j.get("expires_in", 900))).isoformat()
        tmp = _AUTH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_AUTH)
    except Exception as exc:
        logger.debug("persistir auth.json falhou (segue com o token em memória): %s", str(exc)[:80])


def _nous_cred() -> tuple[str, str]:
    """(token, inference_base_url). PREFERE NOUS_API_KEY (key estática do portal — sem OAuth/expiração/rotação;
    o sweep nunca fica sem nous). Senão cai no access_token OAuth do auth.json (auto-renova)."""
    base = os.environ.get("NOUS_BASE_URL", "https://inference-api.nousresearch.com/v1")
    k = os.environ.get("NOUS_API_KEY", "").strip()
    if k:
        return k, base
    _refresh_nous_se_preciso()
    try:
        d = json.loads(_AUTH.read_text(encoding="utf-8"))
        p = (d.get("providers") or {}).get("nous") or {}
        return p.get("access_token", ""), p.get("inference_base_url", base)
    except Exception:
        return "", base


async def _chamar_nous(texto: str, model: str) -> str:
    """Chama o nous (OpenAI-compat) com o token atual do auth.json. 401 = expirado (re-auth hermes)."""
    import httpx
    tok, base = _nous_cred()
    if not tok:
        raise RuntimeError("sem access_token nous (auth.json)")
    async with httpx.AsyncClient(timeout=200) as c:  # nous é lento; "lento tá ok" se a qualidade segura
        # PARAMETRIZAR: stepfun/nemotron são modelos de RACIOCÍNIO — gastam tokens no campo `reasoning`
        # ANTES do `content`. max_tokens ALTO p/ caber raciocínio + JSON; cap baixo deixa content=null
        # (finish_reason 'length') → "JSON inválido". 4000 era curto p/ processos complexos (o raciocínio
        # estourava o teto antes do JSON, ~76% de falha no cluster denso); 8000 dá folga p/ raciocínio+JSON
        # (comprovado: caso que falhava passou a parsear). top_p conservador, temperatura baixa (factual).
        model = modelo_sweep(model)
        while True:
            r = await c.post(f"{base}/chat/completions",
                             headers={"Authorization": f"Bearer {tok}"},
                             json={"model": model, "messages": _prompt(texto), "temperature": 0.1,
                                   "max_tokens": _MAX_TOKENS, "top_p": 0.9})
            if r.status_code < 400 or not modelo_morto(r.status_code, r.text):
                break
            prox = marcar_morto(model, r.status_code, r.text)
            if not prox:
                break
            model = prox
        if r.status_code == 401:
            raise RuntimeError("401 token nous expirado (rode `hermes` p/ re-auth)")
        r.raise_for_status()
        j = r.json()
        esc = (j.get("choices") or [{}])[0]
        msg = esc.get("message", {}) or {}
        # Corte no teto com `content` vazio: o raciocínio comeu o orçamento inteiro e o JSON nunca
        # começou. O `reasoning` truncado não salva (medido: 3/3 falhas) e vira um "JSON inválido"
        # mudo, que culpa o cache. Falar o corte é o que permite girar o botão certo.
        if esc.get("finish_reason") == "length" and not (msg.get("content") or "").strip():
            gasto = ((j.get("usage") or {}).get("completion_tokens")) or _MAX_TOKENS
            raise RuntimeError(f"corte no teto de tokens ({gasto} tokens no raciocínio, content vazio) "
                               f"— suba SEI_FICHA_MAX_TOKENS (atual {_MAX_TOKENS})")
        # content é o normal; se vier vazio (modelo de raciocínio cortado), o JSON pode estar no reasoning.
        return msg.get("content") or msg.get("reasoning") or ""


CEREBRAS_MODEL = os.environ.get("CEREBRAS_MODEL_FAST", "gpt-oss-120b")


async def _chamar_cerebras(texto: str) -> str:
    """Cerebras (gpt-oss-120b, OpenAI-compat) — ULTRARRÁPIDO (~0,04s) e com saldo. Modelo de RACIOCÍNIO:
    max_tokens alto (raciocínio + JSON); lê `content` (ou `reasoning` se cortado). Tier coletor (≠ produtos)."""
    import httpx
    key = os.environ.get("CEREBRAS_API_KEY", "")
    base = os.environ.get("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1")
    if not key:
        raise RuntimeError("sem CEREBRAS_API_KEY")
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{base}/chat/completions",
                         headers={"Authorization": f"Bearer {key}"},
                         json={"model": CEREBRAS_MODEL, "messages": _prompt(texto), "temperature": 0.1,
                               "max_tokens": _MAX_TOKENS, "top_p": 0.9})
        r.raise_for_status()
        msg = (r.json().get("choices") or [{}])[0].get("message", {}) or {}
        return msg.get("content") or msg.get("reasoning") or ""


def _parse_ficha_json(raw: str):
    """Extrai/salva o JSON da ficha de uma resposta possivelmente suja (fences ```), com vírgula final, ou
    com texto em volta. Retorna dict ou None (modelo fraco às vezes malforma). SALVAGE antes de desistir."""
    if not raw:
        return None
    s = raw.strip()
    for pre in ("```json", "```JSON", "```"):
        if s.startswith(pre):
            s = s[len(pre):].strip()
    if s.endswith("```"):
        s = s[:-3].strip()
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    cand = m.group(0)
    for fix in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):  # tenta cru e sem vírgula final
        try:
            obj = json.loads(fix)
            if isinstance(obj, dict):
                return obj
        except Exception:  # noqa: BLE001
            pass
    return None


async def extrair_ficha(texto: str, model: str, provider: str = "gemini") -> dict:
    """Extrai a ficha compacta. provider: 'gemini'/'nous'/'cerebras'. {'_erro'} em falha. RETENTA erros
    transientes do nous (502/503/timeout) E o PARSE (modelo fraco às vezes corta/malforma o JSON)."""
    async def _chamar() -> str:
        if provider == "cerebras":
            return await _chamar_cerebras(texto)
        if provider == "nous":
            ult = None
            for _try in range(3):
                try:
                    return await _chamar_nous(texto, model)
                except Exception as e:  # noqa: BLE001
                    ult = e
                    if any(s in str(e) for s in ("502", "503", "Timeout", "ReadTimeout")):
                        await asyncio.sleep(3)
                        continue
                    raise
            raise ult or RuntimeError("nous falhou")
        from compliance_agent.direcionamento_cerebro import gerar_gemini
        return await gerar_gemini(_prompt(texto), model=model)

    ult_raw = ""
    for tent in range(2):  # parse-retry: pede de novo se vier sem JSON válido
        try:
            raw = await _chamar()
        except Exception as e:  # noqa: BLE001
            return {"_erro": f"{type(e).__name__}: {str(e)[:80]}"}
        ult_raw = raw or ""
        f = _parse_ficha_json(raw)
        if f is not None:
            return f
        if tent == 0:
            await asyncio.sleep(1)
    return {"_erro": "JSON inválido", "_raw": ult_raw[:160]}


def conteudo_real(d: dict) -> str:
    """O conteúdo que IMPORTA = `conteudo_documentos` (texto real dos docs), NÃO `texto` (que é o
    MENU lateral do SEI). Concatena os documentos lidos. Inclui a árvore (cadeia) se houver."""
    partes = []
    for c in (d.get("conteudo_documentos") or []):
        t = c.get("conteudo") if isinstance(c, dict) else str(c)
        if t and len(t) > 40:
            ref = (c.get("doc") or "").strip() if isinstance(c, dict) else ""
            partes.append(f"=== DOCUMENTO: {ref} ===\n{t}" if ref else t)
    for rel in (d.get("cadeia") or []):  # docs dos relacionados (a árvore)
        if rel.get("texto") and len(rel["texto"]) > 40:
            partes.append("[RELACIONADO] " + rel["texto"])
    return "\n\n---\n\n".join(partes)


# MODELO GRÁTIS DO SWEEP — fonte única (20 usos no repo derivam desta constante).
#
# O NOME É HISTÓRICO: a constante se chama STEPFUN porque foi o stepfun que serviu o sweep por
# meses. O catálogo do provedor ROTACIONA, e o id de ontem morre sem aviso:
#   · `stepfun:free` (rótulo original) -> 404 "Model not found";
#   · `stepfun/step-3.7-flash:free` (correção anterior) -> 400 "missing tags";
#   · `stepfun/step-3.7-flash` (pago) -> 404 "requires available credits".
#
# MEDIDO em 2026-08-27, testando os SEIS modelos com `pricing.prompt == 0` do catálogo:
#   meituan/longcat-2.0:free ....... 200 OK, 2,3 s, JSON correto, contexto 1M   <- ÚNICO que serve
#   upstage/solar-pro4:free ........ 400 "missing tags"
#   tencent/hy3:free ............... 400 "missing tags"
#   stepfun/step-3.7-flash:free .... 400 "missing tags"
#   poolside/laguna-xs-2.1:free .... 429 "temporarily unavailable"
#   poolside/laguna-s-2.1:free ..... erro de protocolo
#
# O SINTOMA ENGANAVA: a varredura registrava "três leituras seguidas sem resposta — a cadeia grátis
# está fora … retomar quando a cota renovar", e o log tinha 25 ocorrências de 429. Parecia cota.
# Era modelo inexistente: 13 de 1.170 chamadas ok em 24 h (98,9% de falha) com HTTP 400/404.
# A conta e a chave estavam boas o tempo todo — `meituan/longcat-2.0:free` respondeu de primeira.
#
# COMO CONFERIR quando isto voltar a quebrar (e vai): `GET {base}/v1/models` com a chave do nous e
# filtrar `pricing.prompt == 0`. Não presumir cota antes de testar UM modelo do catálogo vivo.
#
# 09/11/2026 — QUEBROU DE NOVO: `meituan/longcat-2.0:free` -> 404 "no longer free" desde 25/09 (12,5k erros
# em 2 dias, sweep parado 6 semanas sem ninguém notar). Por isso agora é uma LISTA com troca automática:
# o modelo que responder 404/410/400-de-modelo é marcado morto NO PROCESSO e a chamada passa ao próximo.
# Medido em 09/11 (bench JSON PT-BR 3/3 + agulha em processo SEI de 50k tokens):
#   reflection/beam-1.0-501b-a23b:free ... 3,4–5 s, JSON certo, agulha ok, contexto 262k   <- 1º
#   meituan/longcat-2.5:free ............. 10–21 s, JSON certo, agulha ok, contexto 1M     <- 2º
# Só ids `:free` entram (a conta nous não tem crédito, mas a guarda não depende disso).
# 13/11/2026 — `beam-1.0` responde 404 "free period has ended" desde 10/11 (~122 linhas "MORTO (404"
# nos logs do sweep e da varredura): sai do padrão. A troca automática segue valendo para o próximo.
# 29/11/2026 — `longcat-2.5:free` SUMIU da Nous (catálogo de 28/11: só solar-mini4, hy4-flash e step-3.7-flash
# grátis). Bancada mínima (5 processos do cache, extrair_ficha, régua de literalidade: valor/CNPJ da ficha no texto):
#   tencent/hy4-flash:free ...... 3/5 fichas válidas, 7/7 valores/CNPJ literais, ~125 s/proc (1 JSON inválido,
#                                 1 corte no teto de raciocínio)                                  <- ÚNICO vivo
#   stepfun/step-3.7-flash:free . 0/5 — 404 Not Found (listado no /models, mas não serve)
#   upstage/solar-mini4:free .... 0/5 — 404/400
# É coleta (ficha "não conferida — use só como pista"), nunca veredito. Lento: sweep "aos poucos".
_PADRAO_SWEEP = "tencent/hy4-flash:free"
MODELOS_SWEEP = [m.strip() for m in (
    ([os.environ["SEI_MODELO_SWEEP"]] if os.environ.get("SEI_MODELO_SWEEP") else [])
    + os.environ.get("SEI_MODELOS_SWEEP", _PADRAO_SWEEP).split(","))
    if m.strip().endswith(":free")]
MODELOS_SWEEP = list(dict.fromkeys(MODELOS_SWEEP)) or _PADRAO_SWEEP.split(",")
STEPFUN = MODELOS_SWEEP[0]
_MORTOS: set[str] = set()


def modelo_morto(status: int, corpo: str) -> bool:
    """O provedor disse que o MODELO não existe/não é mais grátis (não é cota nem instabilidade)."""
    c = (corpo or "").lower()
    if status in (404, 410):
        return True
    return status in (400, 402, 403) and any(k in c for k in (
        "model", "no longer free", "not found", "missing tags", "credits"))


def modelo_sweep(model: str | None = None) -> str:
    """O modelo do sweep a usar agora: `model` se vivo; senão o 1º vivo da lista (ou o último, se todos
    caíram — aí o erro aparece em vez de sumir)."""
    if model and model not in _MORTOS:
        return model
    vivos = [m for m in MODELOS_SWEEP if m not in _MORTOS]
    return vivos[0] if vivos else MODELOS_SWEEP[-1]


def marcar_morto(model: str, status: int, corpo: str) -> str | None:
    """Marca `model` morto e devolve o substituto vivo, ou None se não há outro."""
    if model not in _MORTOS:
        logger.warning("modelo do sweep MORTO (%s %s) — troco para o próximo da lista: %s",
                       status, model, (corpo or "")[:120])
    _MORTOS.add(model)
    prox = [m for m in MODELOS_SWEEP if m not in _MORTOS]
    return prox[0] if prox else None


async def extrair_ficha_producao(texto: str, preferir_gratis: bool = True) -> tuple[dict, str]:
    """Extrator de PRODUÇÃO. preferir_gratis=True (diretriz do dono): usa o nous stepfun:free (100% grátis,
    sem limite, qualidade comprovada) — mesmo mais lento — e SÓ cai pro gemini-lite se o nous estiver fora
    (502/503 após retry). Retorna (ficha, modelo_usado)."""
    if preferir_gratis:
        # Cerebras gpt-oss-120b primeiro: ultrarrápido + com saldo (acelera MUITO o sweep) e melhor que o
        # stepfun. Tier coletor (produtos seguem gemini). Cai p/ nous stepfun:free e por fim gemini-lite.
        # (Cerebras saiu em 09/11/2026: era crédito único de US$5 e responde 402.)
        f = await extrair_ficha(texto, STEPFUN, provider="nous")
        if not f.get("_erro"):
            return f, "stepfun:free"
        f = await extrair_ficha(texto, MODELO_BARATO, provider="gemini")
        return f, MODELO_BARATO + " (fallback)"
    f = await extrair_ficha(texto, MODELO_BARATO, provider="gemini")
    if not f.get("_erro"):
        return f, MODELO_BARATO
    f = await extrair_ficha(texto, STEPFUN, provider="nous")
    return f, "stepfun:free (fallback)"


def _cached(n: int) -> list[tuple]:
    out = []
    for f in sorted(glob.glob(str(CACHE / "cdp_*.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            cont = conteudo_real(d)
            if len(cont) > 150:  # só processos com CONTEÚDO real (não os que só têm menu)
                out.append((Path(f).stem.replace("cdp_", ""), cont))
        except Exception as exc:
            logger.debug("cache %s ilegível na amostragem: %s", f, str(exc)[:80])
        if len(out) >= n:
            break
    return out


def _resumo_ficha(f: dict) -> str:
    if f.get("_erro"):
        return f"ERRO: {f['_erro']}"
    campos = sum(1 for k in ("objeto", "modalidade", "fundamento_legal", "resumo") if (f.get(k) or "").strip())
    return (f"campos={campos}/4 valores={len(f.get('valores') or [])} cnpjs={len(f.get('cnpjs') or [])} "
            f"flags={len(f.get('red_flags') or [])} relevante={f.get('relevante')} "
            f"tam={len(json.dumps(f, ensure_ascii=False))}ch")


# (tag, model, provider). nous *:free = 100% grátis/sem limite (catálogo nousresearch);
# gemini = a "melhor" de referência (free-tier com limites).
_MODELOS = [
    ("stepfun", STEPFUN, "nous"),                           # modelo vivo do sweep (MODELOS_SWEEP)
    ("g-lite", MODELO_BARATO, "gemini"),                    # gemini free-tier de referência de qualidade
]


async def comparar(n: int):
    _carregar_env_completo()
    procs = _cached(n)
    print(f"Comparando extração em {len(procs)} processos · " + " × ".join(f"{t}({m})" for t, m, _ in _MODELOS) + "\n")
    agg = {t: {"t": 0.0, "ok": 0, "ch": 0, "rel": 0} for t, _, _ in _MODELOS}
    for proc, texto in procs:
        print(f"== {proc}  (texto cru {len(texto)} ch) ==")
        for tag, model, prov in _MODELOS:
            t0 = time.time()
            f = await extrair_ficha(texto, model, provider=prov)
            dt = time.time() - t0
            agg[tag]["t"] += dt
            if not f.get("_erro"):
                agg[tag]["ok"] += 1
                agg[tag]["ch"] += len(json.dumps(f, ensure_ascii=False))
                if f.get("relevante"):
                    agg[tag]["rel"] += 1
            print(f"  [{tag:7}] {dt:.1f}s  {_resumo_ficha(f)}")
            if not f.get("_erro"):
                print(f"            objeto : {(f.get('objeto') or '')[:110]}")
                print(f"            resumo : {(f.get('resumo') or '')[:110]}")
                vc = (f.get('valores') or []) + (f.get('cnpjs') or [])
                if vc:
                    print(f"            val/cnpj: {', '.join(str(x) for x in vc[:5])}")
        print()
    print("=== AGREGADO ===")
    for tag, _, _ in _MODELOS:
        a = agg[tag]
        n_ok = a["ok"] or 1
        print(f"  {tag:7}: {a['ok']}/{len(procs)} ok · {a['t']:.0f}s total ({a['t']/max(len(procs),1):.1f}s/proc) · "
              f"{a['ch']//n_ok} ch/ficha · {a['rel']} relevantes")
    raw_total = sum(len(t) for _, t in procs)
    ref = next((agg[t] for t, _, _ in _MODELOS if agg[t]["ok"]), {"ch": 0, "ok": 1})
    ficha_ch = ref["ch"] // max(ref["ok"], 1)
    if procs and ficha_ch:
        print(f"\nSTORAGE: conteúdo real {raw_total // len(procs)} ch/proc; ficha ~{ficha_ch} ch/proc "
              f"→ ~{(raw_total // len(procs)) // max(ficha_ch, 1)}× menor guardando só a ficha.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--comparar", action="store_true")
    ap.add_argument("--n", type=int, default=10)
    a = ap.parse_args()
    if a.comparar:
        asyncio.run(comparar(a.n))


if __name__ == "__main__":
    main()
