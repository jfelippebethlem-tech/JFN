"""
Querido Diário — API pública do DOERJ histórico.
Open Knowledge Brasil: https://queridodiario.ok.org.br

Permite buscar por palavra-chave em TODOS os diários oficiais do RJ
desde ~2019. Útil para:
  - Verificar se uma empresa já apareceu em publicações suspeitas no passado
  - Rastrear histórico de nomeações de uma pessoa
  - Ver em quantas licitações uma empresa participou
  - Detectar padrões ao longo do tempo

API: https://api.queridodiario.ok.org.br/gazettes
Sem autenticação, gratuita.

ATENÇÃO (corrigido 2026-07-27): `queridodiario.ok.org.br/api/*` é a SPA do site — devolve
HTTP **200 com HTML**, então `r.json()` estourava e o `except` engolia: o coletor inteiro
retornava lista vazia em silêncio. O back-end real é `api.queridodiario.ok.org.br`. Os nomes
dos parâmetros também estavam errados (`territory_id`/`since`/`until`): a API aceita
`territory_ids`, `published_since`, `published_until` e IGNORA os nomes antigos sem erro —
a busca vinha do Brasil inteiro, não do RJ. Verificado contra a API real.
"""

import asyncio
import logging
from datetime import date, timedelta
from typing import Optional

import httpx
from compliance_agent.reporting.intel_base import moeda

QD_API = "https://api.queridodiario.ok.org.br/gazettes"

# ID do município do Rio de Janeiro no Querido Diário
# Para diário ESTADUAL do RJ, usar territory_id do estado
RJ_TERRITORY = "3304557"   # município RJ (tem mais cobertura que o estadual)
RJ_ESTADO    = "33"         # estado RJ


async def buscar_historico(
    termo: str,
    desde: Optional[date] = None,
    ate: Optional[date] = None,
    max_resultados: int = 10,
) -> list[dict]:
    """
    Busca um termo no histórico completo do DOERJ via Querido Diário.
    Retorna lista de publicações encontradas; falha vira [] com log (contrato fixado nos testes).
    Quem vai AFIRMAR ausência a partir do resultado usa `_buscar_medido`.
    """
    _, gazettes, _ = await _buscar_medido(termo, desde, ate, max_resultados)
    return gazettes


async def _buscar_medido(termo: str, desde: Optional[date], ate: Optional[date],
                         max_resultados: int) -> tuple[bool, list[dict], int]:
    """(ok, gazettes, total na fonte). ok=False = a API não respondeu o que devia — INDISPONÍVEL, não "0 publicações"."""
    params = {
        "querystring": termo,
        "territory_ids": RJ_TERRITORY,
        "size": max_resultados,
        "offset": 0,
        "sort_by": "relevance",
    }
    if desde:
        params["published_since"] = desde.strftime("%Y-%m-%d")
    if ate:
        params["published_until"] = ate.strftime("%Y-%m-%d")

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(QD_API, params=params,
                                 headers={"User-Agent": "JFN-Compliance/1.0"})
            # 200 com HTML = SPA/erro de rota: não engolir calado (foi assim que o coletor morreu).
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                corpo = r.json()
                gazettes = corpo.get("gazettes", [])
                return True, gazettes, max(int(corpo.get("total_gazettes") or 0), len(gazettes))
            logging.warning("QueridoDiario: resposta inesperada %s %s",
                            r.status_code, r.headers.get("content-type"))
    except Exception as e:
        logging.warning("QueridoDiario indisponível: %s", e)
    return False, [], 0


async def historico_empresa(cnpj_ou_nome: str, anos: int = 3) -> dict:
    """
    Busca o histórico completo de uma empresa no DOERJ.
    Retorna: total de aparições, tipos de publicação, primeiros resultados.
    API fora → levanta RuntimeError. Antes devolvia `total_publicacoes: 0, tem_sancao_historica: False`,
    que o dossiê (`tools/lex_pesquisa_internet`) publicava como "nada no DOERJ" — e a API não responde da
    VM-1 nem do it-campo (`tools/desmascarar_cpf_externo.py`), ou seja, era o caso comum.
    """
    desde = date.today() - timedelta(days=365 * anos)
    ok, resultados, total = await _buscar_medido(cnpj_ou_nome, desde, None, 100)
    if not ok:
        raise RuntimeError("Querido Diário indisponível — histórico do DOERJ não consultado")

    tipos: dict[str, int] = {}
    excerpts = []
    for r in resultados:
        for exc in r.get("excerpts", []):
            texto = exc.get("text", "").lower()
            # Classifica o tipo pelo conteúdo
            if any(w in texto for w in ["contrato", "contratação", "dispensa"]):
                tipos["contrato"] = tipos.get("contrato", 0) + 1
            elif any(w in texto for w in ["licitação", "pregão", "edital"]):
                tipos["licitacao"] = tipos.get("licitacao", 0) + 1
            elif any(w in texto for w in ["multa", "sanção", "penalidade", "rescisão"]):
                tipos["sancao"] = tipos.get("sancao", 0) + 1
            elif any(w in texto for w in ["nomeação", "nomeado", "cargo"]):
                tipos["nomeacao"] = tipos.get("nomeacao", 0) + 1
            else:
                tipos["outro"] = tipos.get("outro", 0) + 1
            excerpts.append({
                "data": r.get("date"),
                "url": r.get("url"),
                "trecho": exc.get("text", "")[:200],
            })

    return {
        "termo": cnpj_ou_nome,
        "total_publicacoes": total,
        "lidas": len(resultados),
        "tipos": tipos,
        # None = não achei nas lidas, mas há publicação que não li: não é «sem sanção»
        "tem_sancao_historica": True if tipos.get("sancao") else (None if total > len(resultados) else False),
        "excerpts": excerpts[:5],
    }


async def enriquecer_obs_com_historico(session, target_date: date = None) -> list[dict]:
    """
    Para OBs de alto valor do dia, busca histórico da empresa no Querido Diário.
    Alerta quando empresa tem histórico de sanções no DOERJ.
    """
    from compliance_agent.database.models import OrdemBancaria, Alerta

    target_date = target_date or date.today()
    VALOR_MINIMO = 100_000.0

    obs = (
        session.query(OrdemBancaria)
        .filter(
            OrdemBancaria.data_emissao == target_date,
            OrdemBancaria.valor >= VALOR_MINIMO,
            OrdemBancaria.favorecido_nome.isnot(None),
        )
        .all()
    )

    alertas = []
    verificados: set[str] = set()

    for ob in obs:
        nome = (ob.favorecido_nome or "").strip()
        if not nome or nome in verificados:
            continue
        verificados.add(nome)

        try:
            hist = await historico_empresa(nome)
        except RuntimeError as exc:
            # API fora: os nomes restantes também não seriam lidos — para, mas grava os alertas já feitos
            logging.warning("Querido Diário: %s — %d favorecido(s) sem histórico consultado",
                            exc, len({(o.favorecido_nome or "").strip() for o in obs} - verificados) + 1)
            break
        await asyncio.sleep(0.5)

        if hist["tem_sancao_historica"]:
            titulo = f"Histórico de sanções no DOERJ — {nome}"[:300]
            existe = session.query(Alerta).filter_by(titulo=titulo).first()
            if not existe:
                n_sancoes = hist["tipos"].get("sancao", 0)
                alerta = Alerta(
                    tipo="historico_sancao_doerj",
                    severidade="alta",
                    titulo=titulo,
                    descricao=(
                        f"'{nome}' recebeu OB de R$ {moeda(ob.valor)} (nº {ob.numero_ob}) "
                        f"e aparece {hist['total_publicacoes']} vez(es) no histórico do DOERJ "
                        f"nos últimos 3 anos, incluindo {n_sancoes} publicação(ões) de sanção. "
                        f"Verificar se as sanções anteriores foram regularizadas antes do pagamento."
                    ),
                    evidencias=str(hist),
                    data_referencia=target_date,
                    ordem_bancaria_id=ob.id,
                )
                session.add(alerta)
                alertas.append({
                    "ob": ob.numero_ob,
                    "favorecido": nome,
                    "valor": ob.valor,
                    "n_sancoes_historicas": n_sancoes,
                    "total_publicacoes": hist["total_publicacoes"],
                })

    session.commit()
    return alertas

