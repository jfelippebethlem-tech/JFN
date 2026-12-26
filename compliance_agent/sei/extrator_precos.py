# -*- coding: utf-8 -*-
"""Extrai a tabela de ITENS com PREÇO UNITÁRIO de um documento de licitação (homologação/ata/contrato).

Onda 5. Camadas com confiança decrescente — sempre devolve (itens, método, confiança):
  1) tabela PDF estruturada (pdfplumber)        — método 'tabela', conf 0.9   [exige bytes de PDF]
  2) LLM sobre o texto (quando há texto)         — método 'llm_texto', conf 0.8
  3) visão/OCR sobre páginas renderizadas        — método 'visao', conf 0.7    [PDF escaneado]
HONESTO: confiança baixa / sem tabela → ([], 'falha', 0.0). NUNCA chuta número.
⚠️ O mapa de colunas (camada 1) e o prompt (camada 2) ficam genéricos até um EXEMPLO real travar o parser
(SPEC §8). Por isso o piloto (Onda B) salva amostras p/ calibrar.
"""
from __future__ import annotations

import io
import logging
import re

ITEM_SCHEMA = ["item", "descricao", "marca", "unidade", "quantidade",
               "valor_unitario", "valor_total", "fornecedor", "cnpj"]

_COLMAP = {  # cabeçalho (normalizado) → campo do schema
    "descricao": "descricao", "especificacao": "descricao", "objeto": "descricao", "item": "item",
    "marca": "marca", "unidade": "unidade", "und": "unidade", "qtd": "quantidade", "quantidade": "quantidade",
    "valor unitario": "valor_unitario", "preco unitario": "valor_unitario", "vl unit": "valor_unitario",
    "unitario": "valor_unitario", "valor total": "valor_total", "preco total": "valor_total",
    "total": "valor_total", "fornecedor": "fornecedor", "cnpj": "cnpj",
}


logger = logging.getLogger(__name__)


def _num_br(s) -> float | None:
    """'1.234,56' / 'R$ 1.234,56' / '1234.56' / 1234.56 → 1234.56; '1.234' é milhar (tabela brasileira). O modelo devolve o
    preço como número JSON: tratado como texto, 1234.5 virava 12345.0."""
    from compliance_agent.collectors.formato import valor_br, valor_inequivoco
    v = re.sub(r"[^\d,.-]", "", s) if isinstance(s, str) else s
    n = valor_inequivoco(v)
    return valor_br(v) if n is None else n


def _norm_cab(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c)).strip()


def _plausivel(itens: list[dict]) -> bool:
    if not itens:
        return False
    ok = [i for i in itens if i.get("descricao") and i.get("valor_unitario") is not None]
    return len(ok) >= max(1, int(0.6 * len(itens)))


def _norm(itens: list[dict]) -> list[dict]:
    out = []
    for i in itens:
        i = {k: i.get(k) for k in ITEM_SCHEMA if k in i} or i
        i["valor_unitario"] = _num_br(i.get("valor_unitario"))
        i["valor_total"] = _num_br(i.get("valor_total"))
        i["quantidade"] = _num_br(i.get("quantidade"))
        out.append(i)
    return out


def _camada_tabela_pdf(pdf_bytes: bytes) -> list[dict]:
    """pdfplumber: extrai tabelas e mapeia colunas → schema. Genérico até calibração (SPEC §8)."""
    try:
        import pdfplumber
    except ImportError:  # dependência opcional ausente — [] honesto, não erro
        return []
    itens: list[dict] = []
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                for tab in (page.extract_tables() or []):
                    if not tab or len(tab) < 2:
                        continue
                    cab = [_norm_cab(c or "") for c in tab[0]]
                    idx = {j: _COLMAP[c] for j, c in enumerate(cab) if c in _COLMAP}
                    if "valor_unitario" not in idx.values() or "descricao" not in idx.values():
                        continue
                    for linha in tab[1:]:
                        reg = {}
                        for j, val in enumerate(linha):
                            if j in idx:
                                reg[idx[j]] = val
                        if reg.get("descricao") or reg.get("valor_unitario"):
                            itens.append(reg)
    except Exception:  # noqa: BLE001
        return []
    return itens


def _texto_pdf(pdf_bytes: bytes) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except ImportError:  # dependência opcional ausente
        return ""
    except Exception as e:  # noqa: BLE001 — PDF corrompido/protegido: sem texto, com rastro
        logger.debug("pdfplumber não extraiu texto (%s)", str(e)[:80])
        return ""


_PEDACO, _MAX_PEDACOS = 12_000, 12


def _pedacos(texto: str) -> list[str]:
    """Texto em pedaços de até 12 mil letras, quebrados em fim de linha (linha de tabela não se parte)."""
    out, atual = [], ""
    for linha in (texto or "").splitlines(keepends=True):
        if atual and len(atual) + len(linha) > _PEDACO:
            out.append(atual)
            atual = ""
        atual += linha
    return [*out, atual]


def _camada_llm_texto(texto: str, gerar) -> list[dict]:
    """Lê o documento INTEIRO: até 25/12/2026 só as primeiras 12 mil letras iam ao modelo e os itens seguintes sumiam."""
    pedacos = _pedacos(texto)
    if len(pedacos) > _MAX_PEDACOS:
        logger.warning("tabela de preços: lidos %s de %s pedaços do documento", _MAX_PEDACOS, len(pedacos))
    return [i for p in pedacos[:_MAX_PEDACOS] for i in _itens_do_pedaco(p, gerar)]


def _itens_do_pedaco(texto: str, gerar) -> list[dict]:
    prompt = ('Extraia a tabela de itens (preço unitário) deste documento de licitação como JSON: lista de '
              '{"item","descricao","marca","unidade","quantidade","valor_unitario","valor_total","fornecedor","cnpj"}. '
              'Números em formato brasileiro. Se NÃO houver tabela de preços, responda [].\n\nTEXTO:\n' + texto)
    # O desembrulho à mão (`removeprefix("```json")`) só acertava a forma mais simples e
    # devolvia [] para cerca no meio da prosa, vírgula sobrando ou resposta cortada — e []
    # aqui não é "sem tabela de preços": é a tabela sendo jogada fora depois de paga, num
    # documento cujo preço unitário é a matéria-prima do sobrepreço. Parse único da casa.
    from compliance_agent.llm.json_resposta import parse_json_llm

    try:
        data = parse_json_llm(gerar(prompt))
    except (ValueError, TypeError) as e:  # o gerador falhou/devolveu lixo — não é achado
        logger.debug("camada LLM de preços não produziu JSON: %s", e)
        return []
    return data if isinstance(data, list) else []


def extrair_itens(conteudo, *, gerar=None, ver_imagem=None) -> tuple[list[dict], str, float]:
    """`conteudo` = bytes de PDF OU texto (str). Devolve (itens, metodo, confianca). Honesto: ([],'falha',0)."""
    pdf_bytes = conteudo if isinstance(conteudo, (bytes, bytearray)) else None
    texto = conteudo if isinstance(conteudo, str) else ""

    if pdf_bytes:
        itens = _camada_tabela_pdf(pdf_bytes)
        if _plausivel(itens):
            return _norm(itens), "tabela", 0.9
        texto = texto or _texto_pdf(pdf_bytes)

    if texto.strip() and gerar:
        itens = _camada_llm_texto(texto, gerar)
        if _plausivel(itens):
            return _norm(itens), "llm_texto", 0.8

    if pdf_bytes and ver_imagem:
        try:
            itens = ver_imagem(pdf_bytes)  # hook de visão/OCR (renderiza página → modelo)
            if _plausivel(itens):
                return _norm(itens), "visao", 0.7
        except Exception:  # noqa: BLE001
            pass

    return [], "falha", 0.0
