"""
Coletor do PNCP — Portal Nacional de Contratações Públicas.
API pública, sem autenticação.

Usos:
  1. Verificar se OBs acima de R$30k têm contrato publicado no PNCP
     (obrigatório desde Lei 14.133/21 art. 94)
  2. Buscar contratos de um fornecedor específico (CNPJ)
  3. Coletar licitações abertas de órgãos do RJ para monitoramento

Endpoint principal:
  https://pncp.gov.br/api/pncp/v1/contratos
  Parâmetros: cnpjOrgao, dataInicial, dataFinal, pagina, tamanhoPagina
"""

import asyncio
import re
from datetime import date, timedelta
from typing import Optional

import logging

import httpx
import requests

from compliance_agent.collectors import pdf_isolado
from compliance_agent.adaptadores import rede_segura
from compliance_agent.collectors.arquivos import abrir_banco

logger = logging.getLogger(__name__)


class PncpIndisponivel(RuntimeError):
    """A requisição ao PNCP falhou. NÃO é o mesmo que 'não há arquivo' — quem trata deve
    poder retentar depois, em vez de gravar uma ausência que nunca mais será revisitada."""

PNCP_BASE = "https://pncp.gov.br/api/pncp/v1"
# API de CONSULTA (publica, sem login) — Onda 2. Difere da de gestao (api/pncp/v1).
CONSULTA_BASE = "https://pncp.gov.br/api/consulta/v1"

# Modalidades (codigoModalidadeContratacao) — a API EXIGE este parametro. Quando o
# chamador nao especifica, varremos as de maior relevancia fiscalizatoria.
#   4=Concorrencia-Eletronica · 6=Pregao-Eletronico · 8=Dispensa · 9=Inexigibilidade
MODALIDADES_PADRAO = [6, 8, 9, 4]
# Coleta em segundo plano: todas. Até 25/12/2026 usava as quatro acima e nunca trouxe credenciamento (40 no RJ só em
# 11/2026), concorrência e pregão presenciais, diálogo competitivo, concurso nem leilão.
MODALIDADES_TODAS = list(range(1, 14))
CNPJ_ESTADO_RJ = "42498600000171"
MODALIDADE_NOME = {
    1: "Leilao-Eletronico", 2: "Dialogo Competitivo", 3: "Concurso",
    4: "Concorrencia-Eletronica", 5: "Concorrencia-Presencial", 6: "Pregao-Eletronico",
    7: "Pregao-Presencial", 8: "Dispensa", 9: "Inexigibilidade", 10: "Manifestacao de Interesse",
    11: "Pre-qualificacao", 12: "Credenciamento", 13: "Leilao-Presencial",
}


async def _get_pncp(endpoint: str, params: dict) -> Optional[dict]:
    url = f"{PNCP_BASE}{endpoint}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(url, params=params,
                                 headers={"User-Agent": "JFN-Compliance/1.0"})
            if r.status_code == 200:
                return r.json()
            if r.status_code in (204, 404):
                # 204/404 é a FONTE respondendo "não há" — fato, não falha. Devolver None aqui
                # faria o chamador retentar para sempre um recurso que não existe.
                return []
            logger.warning("PNCP %s: HTTP %s", endpoint, r.status_code)
    except Exception as exc:
        logger.warning("PNCP %s indisponível (None pode ser falso 'sem contrato'): %s %s", endpoint, type(exc).__name__, exc)
    return None


# HTTP 429 = o PNCP pedindo para esperar. Medido no run de 09/11/2026 do `jfn-fisc-refresh`: 751
# respostas 429 tratadas como erro comum (2/4 s de sono e desistência na 3ª) — semestre com buraco.
_TENTATIVAS_429 = 5
_TETO_ESPERA_429 = 120.0
_PRAZO = 30.0       # 28/12/2026: a página levava 18 a 22 s; a que passava de 30 s estourava igual nas três tentativas


def _retry_after(r) -> Optional[float]:
    """Segundos pedidos pelo `Retry-After` (só a forma numérica; data HTTP é ignorada)."""
    try:
        v = float(str((getattr(r, "headers", None) or {}).get("Retry-After", "")).strip())
        return v if v >= 0 else None
    except ValueError:
        return None


async def _get_consulta(endpoint: str, params: dict,
                        _info: Optional[dict] = None) -> tuple[Optional[dict], str]:
    """GET na API de CONSULTA do PNCP (sem login). Devolve `(json|None, motivo)`.

    O MOTIVO existe para o retry escolher a espera. Antes esta função engolia o status e devolvia
    `None` igual para timeout e para 5xx — e o `_consulta_retry` tratava tudo como congestionamento,
    dormindo 60 s contra um servidor que havia respondido "não" em 0,2 s (503 medido em 31/07/26,
    travando `/api/pncp` e `/api/sei/direcionamento` na cara do auditor).

      "ok"   — 200 com JSON
      "http" — o servidor RESPONDEU um erro (5xx/4xx): não é congestionamento nosso
      "rede" — timeout/conexão: o caso para o qual o backoff longo foi escrito
      "limite" — HTTP 429: a fonte pediu para esperar; o `Retry-After` vai em `_info["retry_after"]`
    """
    try:
        async with httpx.AsyncClient(timeout=(_info or {}).get("prazo", _PRAZO)) as client:
            r = await client.get(f"{CONSULTA_BASE}{endpoint}", params=params,
                                 headers={"User-Agent": "JFN-Compliance/2.0"})
            if r.status_code == 200:
                return r.json(), "ok"
            if r.status_code in (204, 404):
                # A FONTE disse "não há" (204 = sem conteúdo): fato, não falha — igual ao `_get_pncp`.
                # Tratar como "http" fazia o `_consulta_retry` pedir 3× a mesma página vazia com
                # 2/4/6 s de espera: a maioria dos pares órgão×mês é 204, e o `--incremental` do
                # jfn-intel-cache estourava as 2 h de TimeoutStartSec (medido 09-10/09/2026).
                return {"data": [], "totalPaginas": 0}, "ok"
            if r.status_code == 429:
                if _info is not None:
                    _info["retry_after"] = _retry_after(r)
                logger.warning("PNCP %s devolveu HTTP 429 (limite de taxa) — vai esperar e retentar",
                               endpoint)
                return None, "limite"
            logger.warning("PNCP %s devolveu HTTP %s (None pode ser falso 'sem contrato')",
                           endpoint, r.status_code)
            return None, "http"
    except Exception as exc:
        logger.warning("PNCP %s indisponível (None pode ser falso 'sem contrato'): %s %s", endpoint, type(exc).__name__, exc)
        return None, "rede"


def _simplificar_contratacao(it: dict) -> dict:
    """Normaliza uma contratacao do PNCP no shape do contrato /api/pncp.

    docs/red_flags ficam vazios aqui (preenchidos na Onda 2c, ao baixar e analisar o
    edital/TR). Mantem proveniencia (link, numeroControlePNCP) p/ rastreabilidade."""
    org = it.get("orgaoEntidade") or {}
    uni = it.get("unidadeOrgao") or {}
    return {
        "id_pncp": it.get("numeroControlePNCP"),
        "objeto": it.get("objetoCompra"),
        "valor": it.get("valorTotalEstimado") or it.get("valorTotalHomologado"),
        "modalidade": it.get("modalidadeNome"),
        "situacao": it.get("situacaoCompraNome"),
        "orgao_cnpj": org.get("cnpj"),
        "orgao": org.get("razaoSocial"),
        "unidade": uni.get("nomeUnidade"),
        "uf": uni.get("ufSigla"),
        "municipio": uni.get("municipioNome"),
        "data_abertura": it.get("dataAberturaProposta"),
        "data_encerramento": it.get("dataEncerramentoProposta"),
        "processo": it.get("processo"),
        "link": it.get("linkSistemaOrigem"),
        "docs": [],        # Onda 2c
        "red_flags": [],   # Onda 2c
    }


def _janelas_de_um_ano(ini: date, fim: date):
    """A API recusa intervalo maior que 365 dias."""
    while ini <= fim:
        ate = min(fim, ini + timedelta(days=364))
        yield ini, ate
        ini = ate + timedelta(days=1)


async def buscar_contratacoes(
    uf: str = "RJ",
    data_ini: Optional[date] = None,
    data_fim: Optional[date] = None,
    modalidade: Optional[int] = None,
    abertos: bool = False,
    orgao_cnpj: Optional[str] = None,
    max_paginas: Optional[int] = 3,
) -> list[dict]:
    """Consulta contratacoes no PNCP (API publica de consulta) — Onda 2.

    abertos=False: historico por publicacao (janela data_ini..data_fim).
    abertos=True:  contratacoes com PROPOSTA EM ABERTO (fiscalizacao preventiva) —
                   a API exige dataFinal >= hoje (prazo de encerramento futuro); sem modalidade, traz TODAS numa consulta só.
    modalidade=None varre MODALIDADES_PADRAO no histórico. `orgao_cnpj`: CNPJ do ente ou UG do Estado (6 dígitos, que é o
    `codigoUnidade` do PNCP); o filtro vai na consulta e traz todas as páginas. `max_paginas=None` lê até o fim.
    Fonte fora do ar sem nada lido levanta `PncpIndisponivel`; página que falha no meio vai ao log. Dedup por id_pncp.

    25/12/2026: o órgão era filtrado DEPOIS do corte de páginas (de 50 em 50 do RJ inteiro) e a UG era comparada com CNPJ.
    """
    hoje = date.today()
    if abertos:
        # propostas abertas: encerramento entre hoje e +N dias
        d_fim = data_fim if data_fim and data_fim >= hoje else hoje + timedelta(days=30)
        endpoint, janelas = "/contratacoes/proposta", [{"dataFinal": d_fim.strftime("%Y%m%d")}]
        modalidades = [modalidade]
    else:
        d_fim = data_fim or hoje
        endpoint = "/contratacoes/publicacao"
        janelas = [{"dataInicial": i.strftime("%Y%m%d"), "dataFinal": f.strftime("%Y%m%d")}
                   for i, f in _janelas_de_um_ano(data_ini or (hoje - timedelta(days=30)), d_fim)]
        modalidades = [modalidade] if modalidade else MODALIDADES_PADRAO
    filtro = {"uf": uf.upper()} if uf else {}
    alvo = re.sub(r"\D", "", orgao_cnpj or "")
    ug = alvo if len(alvo) == 6 else None
    if alvo:
        filtro["cnpj"] = CNPJ_ESTADO_RJ if ug else alvo
        max_paginas = None
        if ug:
            filtro["codigoUnidadeAdministrativa"] = ug

    out: dict[str, dict] = {}
    falhas = []
    for janela in janelas:
        for mod in modalidades:
            pagina = 1
            while True:
                params = {**janela, **filtro, "pagina": pagina, "tamanhoPagina": 50}
                if mod:
                    params["codigoModalidadeContratacao"] = mod
                j, motivo = await _get_consulta(endpoint, params)
                if j is None:
                    falhas.append(f"{janela} modalidade {mod or 'todas'} página {pagina}: {motivo}")
                    break
                data = j.get("data") or []
                for it in data:
                    # confere o que o servidor filtrou: parâmetro ignorado não pode virar contratação de outro órgão
                    if alvo and re.sub(r"\D", "", (it.get("orgaoEntidade") or {}).get("cnpj", "")) != filtro["cnpj"]:
                        continue
                    if ug and str((it.get("unidadeOrgao") or {}).get("codigoUnidade")) != ug:
                        continue
                    if cid := it.get("numeroControlePNCP"):
                        out.setdefault(cid, _simplificar_contratacao(it))
                if not data or pagina >= (j.get("totalPaginas") or 1) or pagina == max_paginas:
                    break
                pagina += 1
                await asyncio.sleep(0.2)
    if falhas:
        logger.warning("PNCP: %d consulta(s) de contratações falharam, a lista está incompleta: %s", len(falhas), falhas[:3])
        if not out:
            raise PncpIndisponivel(f"PNCP não respondeu: {falhas[0]}")
    return list(out.values())


# ---------------------------------------------------------------------------
# Onda 2c — baixar documentos do edital (PDF/ZIP/DOCX → texto) p/ red flags Lex
# ---------------------------------------------------------------------------

def _parse_id_pncp(id_pncp: str) -> Optional[tuple]:
    """'CNPJ-modulo-SEQ/ANO' -> (cnpj, ano, seq:int). Ex.: 42441758000105-1-000101/2025."""
    try:
        esq, ano = id_pncp.split("/")
        partes = esq.split("-")
        cnpj = re.sub(r"\D", "", partes[0])
        seq = int(re.sub(r"\D", "", partes[-1]))
        if len(cnpj) != 14:
            return None
        return cnpj, ano.strip(), seq
    except Exception:
        return None


_ITENS_POR_PAGINA = 500


async def itens_da_compra(pedir, cnpj: str, ano: str, seq: int) -> list[dict]:
    """TODOS os itens de uma compra: caminho único dos três leitores. `pedir(rota, params)` devolve a lista (ou vazio) e
    levanta `PncpIndisponivel` quando a fonte não responde.

    25/12/2026: sem `tamanhoPagina` a API devolve 10 itens e não avisa; os vencedores e preços do 11º em diante nunca
    entravam. Página de tamanho redondo pode ser corte do servidor: pede-se a seguinte até vir vazia ou repetida."""
    itens: dict = {}
    pagina = 1
    while True:
        lote = await pedir(f"/orgaos/{cnpj}/compras/{ano}/{seq}/itens",
                           {"pagina": pagina, "tamanhoPagina": _ITENS_POR_PAGINA}) or []
        antes = len(itens)
        for it in lote:
            itens.setdefault((it.get("numeroItem"), it.get("descricao")), it)
        if len(itens) == antes or len(lote) % 10:
            return list(itens.values())
        pagina += 1


async def pedir_ou_falhar(rota: str, params: dict) -> list[dict]:
    """`_get_pncp` que separa "a fonte não respondeu" (levanta) de "a fonte diz que não há" (lista vazia)."""
    corpo = await _get_pncp(rota, params)
    if corpo is None:
        raise PncpIndisponivel(f"PNCP não respondeu: {rota}")
    return corpo


async def buscar_itens(id_pncp: str) -> list[dict]:
    """Itens com PREÇO UNITÁRIO de uma contratação (a 'tabela de preço' da Lei 14.133, ESTRUTURADA).

    Resolve o muro da Onda 2: a ARP/tabela de itens NÃO é alcançável raspando a árvore SEI (processos
    acessíveis via OB são de pagamento), mas o PNCP a expõe estruturada, pública e sem login —
    `GET /api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens`. Insumo do extrator de preço e do conluio
    (comparar valor unitário entre fornecedores do mesmo objeto). id_pncp vem de `buscar_contratacoes`.
    Levanta `PncpIndisponivel` se a fonte não responder e ValueError para número de CONTRATO (`-2-`): o sequencial do
    contrato na rota de compras traz os itens de OUTRA licitação.
    """
    pr = _parse_id_pncp(id_pncp)
    if not pr:
        return []
    if id_pncp.split("-")[1] != "1":
        raise ValueError(f"{id_pncp} não é número de compra (módulo 1) do PNCP")
    itens = await itens_da_compra(pedir_ou_falhar, *pr)
    out = []
    for it in itens:
        out.append({
            "numero": it.get("numeroItem"),
            "descricao": it.get("descricao"),
            "quantidade": it.get("quantidade"),
            "unidade": it.get("unidadeMedida"),
            "valor_unitario": it.get("valorUnitarioEstimado"),
            "valor_total": it.get("valorTotal"),
            "ncm_catmat": it.get("ncmNbsCodigo") or it.get("catalogo"),
            "situacao": it.get("situacaoCompraItemNome"),
        })
    return out


def _paginas_de_pdf(blob: bytes) -> list[str]:
    """Texto de cada página, até a última. PyMuPDF primeiro (edital de 400 mil letras: >1 min no pypdf).
    PDF pesado vai para um processo com teto de memória (`pdf_isolado`)."""
    if len(blob) > pdf_isolado.PESADO_BYTES:
        paginas = pdf_isolado.paginas(blob)
        if paginas is None:
            logger.warning("PNCP: PDF de %.1f MB não lido (memória, tempo ou arquivo defeituoso)", len(blob) / 1e6)
            return [f"[⚠️ ARQUIVO NÃO LIDO: PDF de {len(blob) / 1e6:.1f} MB passou do limite de memória ou de tempo, ou está defeituoso.]"]
        return paginas
    try:
        import pymupdf

        with pymupdf.open(stream=blob, filetype="pdf") as d:
            return [p.get_text() or "" for p in d]
    except (ImportError, RuntimeError, ValueError, TypeError) as exc:
        logger.debug("PyMuPDF não leu o PDF do PNCP (tenta o pypdf): %s", exc)
    try:
        import io

        from pypdf import PdfReader
        return [p.extract_text() or "" for p in PdfReader(io.BytesIO(blob)).pages]
    except Exception:
        return []


def _texto_de_pdf(blob: bytes) -> str:
    """O PDF inteiro. Parava na página 12 (até 25/12/2026) e depois na 600 ou em 400 mil letras, sem aviso."""
    return "\n".join(_paginas_de_pdf(blob))


def _cortar(texto: str, teto: int | None, blob: bytes = b"") -> tuple[str, dict]:
    """(texto, registro do corte). Dentro do teto: igual e {}. Cortado: o que ficou de fora vai escrito no fim do texto e no registro."""
    if teto is None or len(texto) <= teto:
        return texto, {}
    reg = {"letras_fora": len(texto) - teto}
    if blob[:4] == b"%PDF":
        fim, inteiras, paginas = -1, 0, _paginas_de_pdf(blob)
        for p in paginas:
            fim += len(p) + 1
            inteiras += fim <= teto
        reg.update(paginas=len(paginas), paginas_fora=len(paginas) - inteiras)
    pag = f"{reg['paginas_fora']} de {reg['paginas']} páginas e " if "paginas" in reg else ""
    return texto[:teto] + f"\n[⚠️ TEXTO PARCIAL: {pag}{reg['letras_fora']} letras deste arquivo ficaram fora (limite de leitura).]", reg


def _texto_de_docx(blob: bytes) -> str:
    try:
        import io
        import zipfile

        z = zipfile.ZipFile(io.BytesIO(blob))
        if "word/document.xml" in z.namelist():
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
            return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))
    except Exception as exc:
        logger.debug("docx do PNCP ilegível (segue sem texto do edital): %s", exc)
    return ""


def _extrair_texto(nome: str, blob: bytes) -> str:
    """Extrai texto de PDF, ZIP (PDFs/DOCX internos) ou DOCX. '' se não suportado."""
    if blob[:4] == b"%PDF":
        return _texto_de_pdf(blob)
    if blob[:2] == b"PK":  # zip (pode ser .docx OU um .zip com PDFs)
        if nome.lower().endswith(".docx"):
            return _texto_de_docx(blob)
        try:
            import io
            import zipfile

            z = zipfile.ZipFile(io.BytesIO(blob))
            partes = []
            for n in z.namelist():
                inner = z.read(n)
                if n.lower().endswith(".pdf") or inner[:4] == b"%PDF":
                    partes.append(_texto_de_pdf(inner))
                elif n.lower().endswith(".docx"):
                    partes.append(_texto_de_docx(inner))
            return "\n".join(p for p in partes if p)
        except Exception:
            return ""
    return ""


async def baixar_documentos(id_pncp: str, max_arquivos: int = 5, max_chars: int | None = 80_000, *,
                            ordem=None, exigir: bool = False) -> list[dict]:
    """Baixa os arquivos de uma contratação do PNCP e extrai o texto (PDF/ZIP/DOCX).

    Retorna [{titulo, tipo, url, n_chars, texto}]. Idempotente (cache em data/pncp_cache/).
    O texto alimenta os red flags do Lex (Onda 2c). Sem login (API pública).
    `ordem`: chave de ordenação dos arquivos, para o corte não deixar de fora o que importa. `exigir`: fonte que não
    respondeu levanta `PncpIndisponivel` em vez de parecer contratação sem arquivo.
    """
    parsed = _parse_id_pncp(id_pncp)
    if not parsed:
        return []
    cnpj, ano, seq = parsed
    meta = await _get_pncp(f"/orgaos/{cnpj}/compras/{ano}/{seq}/arquivos", {})
    if meta is None and exigir:
        raise PncpIndisponivel(f"PNCP não respondeu para a compra {cnpj}/{ano}/{seq}")
    arquivos = meta if isinstance(meta, list) else (meta or {}).get("data", []) if meta else []
    if ordem:
        arquivos = sorted(arquivos or [], key=ordem)
    fora = [{"titulo": a.get("titulo") or a.get("nomeArquivo") or "", "tipo": a.get("tipoDocumentoNome"), "url": a.get("url") or a.get("uri"),
             "n_chars": 0, "texto": "", "falhou": False, "fora_do_teto": True} for a in (arquivos or [])[max_arquivos:]] if exigir else []
    return await _ler_arquivos(arquivos, max_arquivos, max_chars) + fora


async def _ler_arquivos(arquivos: list[dict] | None, max_arquivos: int, max_chars: int | None) -> list[dict]:
    """Baixa e extrai cada arquivo: [{titulo, tipo, url, n_chars, texto, falhou}]; `max_chars` None = tudo. Corte vai escrito no
    texto e em `letras_fora`/`paginas_fora` (`n_chars` conta só o que é do arquivo). `falhou` separa "não consegui baixar" de
    "baixei e não tem texto": sem ele, queda de rede virava contrato digitalizado ou edital lido inteiro."""
    out: list[dict] = []
    total = 0
    for a in (arquivos or [])[:max_arquivos]:
        url = a.get("url") or a.get("uri")
        if not url:
            continue
        nome = a.get("titulo") or a.get("nomeArquivo") or ""
        if max_chars is not None and total >= max_chars:      # 26/12/2026: baixava e abria os anexos seguintes para guardar 0 letra (9 páginas = 763 MB)
            out.append({"titulo": nome, "tipo": a.get("tipoDocumentoNome"), "url": url, "n_chars": 0, "texto": "",
                        "falhou": False, "fora_do_teto": True})
            continue
        try:
            # URL vem do JSON do PNCP (dado externo): cliente seguro anti-SSRF (O0.4)
            d = await rede_segura.obter_async(url, "pncp", timeout=90, headers={"User-Agent": "JFN-Compliance/2.0"})
            blob = d.content if d.status_code == 200 else b""
            falhou = not blob and d.status_code not in (404, 410)      # retirado da fonte é fato; o resto se tenta de novo
        except (requests.RequestException, rede_segura.RedeBloqueada) as exc:  # rede/timeout/SSRF
            logger.debug("PNCP: falha ao baixar %s: %s", url, exc)
            blob, falhou = b"", True
        cheio = _extrair_texto(nome, blob) if blob else ""
        texto, corte = _cortar(cheio, None if max_chars is None else max_chars - total, blob)
        lidas = len(cheio) - corte.get("letras_fora", 0)
        total += lidas
        if corte:
            logger.warning("PNCP: %s lido em parte: %s", nome or url, corte)
        out.append({"titulo": nome, "tipo": a.get("tipoDocumentoNome"), "url": url, "n_chars": lidas,
                    "texto": texto, "falhou": falhou, **corte})
        await asyncio.sleep(0.2)
    return out


async def baixar_arquivos_contrato(cnpj: str, ano, seq, *, max_arquivos: int = 10,
                                   max_chars: int | None = None) -> list[dict]:
    """Baixa os arquivos do CONTRATO (instrumento assinado) e extrai o texto.

    Endpoint distinto do de compras: ``/orgaos/{cnpj}/contratos/{ano}/{seq}/arquivos``. Os
    sequenciais de compra e de contrato são numerações INDEPENDENTES — usar o seq de contrato
    na rota de compras traz o documento de outra licitação.

    Devolve [{titulo, tipo, url, n_chars, texto, falhou}]. É aqui que mora a íntegra: o PDF assinado
    cita o processo SEI que originou a contratação (ver ``processos_sei_no_texto``).
    """
    meta = await _get_pncp(f"/orgaos/{cnpj}/contratos/{ano}/{seq}/arquivos", {})
    if meta is None:
        # None = a REQUISIÇÃO falhou (502/503/timeout/disconnect do PNCP), que é diferente de
        # "o contrato não tem arquivo publicado". Confundir os dois grava ausência como fato e
        # exclui o contrato do universo para sempre — aconteceu com 455 registros em 2026-09-05.
        raise PncpIndisponivel(f"PNCP não respondeu para contrato {cnpj}/{ano}/{seq}")
    return await _ler_arquivos(meta if isinstance(meta, list) else (meta or {}).get("data", []), max_arquivos, max_chars)


# O nº de processo SEI.RIO citado no corpo do contrato é a ponte para o SEI municipal. Vem do
# documento ASSINADO — procedência muito melhor que raspar o campo `objeto` do registro PNCP.
# Larga de proposito, medido em 316 integras: o DV obrigatorio perdia 12 contratos (47,5% ->
# 51,3%). O cabecalho cita o processo sem DV ("002200.000007/2025") e ha orgao com 5 digitos
# ("00700.000789/2025-78"). O \b nas pontas evita casar pedaco de numero maior.
_RE_SEI_NO_TEXTO = re.compile(r"\b\d{5,6}\.\d{6}/\d{4}(?:-\d{2})?\b")


def processos_sei_no_texto(texto: str) -> list[str]:
    """Nºs de processo SEI.RIO citados num texto, sem repetição e em ordem estável."""
    if not texto:
        return []
    return sorted(set(_RE_SEI_NO_TEXTO.findall(texto)))


async def buscar_contratos_fornecedor(
    cnpj_fornecedor: str,
    data_inicial: date,
    data_final: date,
) -> list[dict]:
    """Retorna contratos de um fornecedor (por CNPJ) em um período."""
    cnpj = re.sub(r"\D", "", cnpj_fornecedor)
    if len(cnpj) != 14:
        return []

    # A API IGNORA `cnpjFornecedor` (medido em 09/08/2026): não filtra e não dá erro. Até 25/12/2026 filtrávamos aqui a 1ª
    # página do país e a rota dizia «0 contratos» para quem tem. A base local guarda os contratos do Estado e da Prefeitura.
    from compliance_agent.editais.db import conectar_ro
    con = conectar_ro()
    try:
        cur = con.execute(
            "SELECT numero_controle_pncp, orgao_nome, unidade, fornecedor_documento, fornecedor_nome, tipo, objeto, valor_inicial, "
            "valor_global, data_assinatura, vigencia_ini, vigencia_fim, num_aditivos, coletado_em FROM pcrj_contratos "
            "WHERE fornecedor_documento = ? AND data_assinatura BETWEEN ? AND ? ORDER BY data_assinatura DESC",
            (cnpj, data_inicial.isoformat(), data_final.isoformat()))
        nomes = [c[0] for c in cur.description]
        return [dict(zip(nomes, r)) for r in cur]
    finally:
        con.close()


async def verificar_obs_sem_pncp(session, target_date: date = None) -> list[dict]:
    """
    Para cada OB acima de R$30k do dia, verifica se há contrato publicado
    no PNCP para o mesmo CNPJ favorecido. Gera alertas para os que não têm.

    Lei 14.133/21 art. 94: contratos devem ser publicados no PNCP.
    """
    from compliance_agent.database.models import OrdemBancaria

    target_date = target_date or date.today()
    MINIMO = 30_000.0
    JANELA_DIAS = 365  # contrato pode ter sido assinado até 1 ano antes da OB

    obs = (
        session.query(OrdemBancaria)
        .filter(
            OrdemBancaria.data_emissao == target_date,
            OrdemBancaria.valor >= MINIMO,
            OrdemBancaria.favorecido_cpf.isnot(None),
        )
        .all()
    )

    alertas = []
    verificados = set()  # evita checar mesmo CNPJ múltiplas vezes

    for ob in obs:
        cnpj = re.sub(r"\D", "", str(ob.favorecido_cpf or ""))
        if len(cnpj) != 14 or cnpj in verificados:
            continue
        verificados.add(cnpj)

        data_ini = target_date - timedelta(days=JANELA_DIAS)
        contratos = await buscar_contratos_fornecedor(cnpj, data_ini, target_date)
        await asyncio.sleep(0.3)

        if not contratos:
            # NÃO se afirma ausência com esta fonte. A consulta do PNCP ignora o filtro por
            # fornecedor (medido em 2026-08-09), então "nenhum contrato encontrado" aqui significa
            # "não achei nesta janela e nesta página", não "não existe contrato". Um alerta de
            # severidade ALTA dizendo "pagamento sem amparo contratual" construído sobre isso seria
            # acusação a partir de lacuna — o oposto da regra INDISPONÍVEL ≠ 0.
            # O detector nunca chegou a rodar (0 alertas no acervo); fica desligado até haver fonte
            # que sustente a afirmação (consulta por fornecedor ou varredura completa por órgão).
            logger.info("pncp_sem_contrato NÃO emitido p/ %s: a fonte não permite afirmar ausência",
                        cnpj)
            continue

    session.commit()
    return alertas


# ---------------------------------------------------------------------------
# Municipal Rio (PCRJ) — contratos por CNPJ do órgão + contratações por IBGE
# ---------------------------------------------------------------------------

MUNICIPIO_RIO_IBGE = "3304557"
CNPJ_PCRJ = "42498733000148"   # MUNICIPIO DE RIO DE JANEIRO (esfera M)


async def _consulta_retry(endpoint: str, params: dict, tentativas: int = 3) -> Optional[dict]:
    """_get_consulta com retry/backoff — o PNCP devolve timeout transitório sob volume.

    A espera segue o MOTIVO da falha, não um número fixo: congestionamento (timeout/conexão) merece
    a paciência longa para a qual este backoff foi escrito; erro HTTP não merece, porque a fonte já
    respondeu. Insistir 60 s contra um 503 instantâneo travava a rota do painel sem ajudar ninguém —
    se a fonte caiu, o sweep volta na próxima janela.

    O 429 tem trilho próprio: backoff exponencial (5·2^n s) ou o `Retry-After` se maior, com teto
    de `_TETO_ESPERA_429` por espera e até `_TENTATIVAS_429` tentativas.
    """
    i, prazo = 0, _PRAZO
    while True:
        info: dict = {"prazo": prazo}
        j, motivo = await _get_consulta(endpoint, params, info)
        if j is not None:
            return j
        limite = _TENTATIVAS_429 if motivo == "limite" else tentativas
        if i >= limite - 1:
            return None
        if motivo == "limite":
            espera = min(max(5.0 * 2 ** i, info.get("retry_after") or 0.0), _TETO_ESPERA_429)
        else:
            espera = (20 if motivo == "rede" else 2) * (i + 1)
            prazo += _PRAZO if motivo == "rede" else 0
        await asyncio.sleep(espera)
        i += 1


def _simplificar_contrato_pcrj(it: dict) -> dict:
    """Mapeia /contratos (consulta v1) → shape da tabela pcrj_contratos."""
    org = it.get("orgaoEntidade") or {}
    uni = it.get("unidadeOrgao") or {}
    return {
        "numero_controle_pncp": it.get("numeroControlePNCP") or it.get("numeroControlePncpCompra"),
        "numero_compra": it.get("numeroControlePncpCompra"),
        "ano": it.get("anoContrato"),
        "orgao_cnpj": org.get("cnpj"),
        "orgao_nome": org.get("razaoSocial"),
        "unidade": uni.get("nomeUnidade"),
        "fornecedor_documento": it.get("niFornecedor"),
        "fornecedor_nome": it.get("nomeRazaoSocialFornecedor"),
        "tipo": (it.get("tipoContrato") or {}).get("nome"),
        "objeto": it.get("objetoContrato"),
        "valor_inicial": it.get("valorInicial"),
        "valor_global": it.get("valorGlobal"),
        "data_assinatura": it.get("dataAssinatura"),
        "vigencia_ini": it.get("dataVigenciaInicio"),
        "vigencia_fim": it.get("dataVigenciaFim"),
        "num_aditivos": it.get("numeroRetificacao") or 0,
        "fonte": "pncp",
    }


async def coletar_contratos_pcrj(data_ini: str, data_fim: str,
                                 cnpj_orgao: str = CNPJ_PCRJ) -> dict:
    """Contratos/empenhos do órgão municipal (datas AAAAMMDD).

    HONESTIDADE: se a 1ª página falhar, retorna verificado=False (INDISPONÍVEL ≠ 0). Se uma página
    POSTERIOR falhar, os itens colhidos valem, mas o retorno é `parcial=True` e `verificado=False` —
    antes o `break` devolvia `verificado: True` sobre um conjunto incompleto (laudo 13/11/2026; 751 de
    774 chamadas com 429 no refresh de 09/11).
    """
    itens: list[dict] = []
    pagina = 1
    total = 1
    while True:
        j = await _consulta_retry("/contratos", {
            "dataInicial": data_ini, "dataFinal": data_fim,
            "cnpjOrgao": cnpj_orgao, "pagina": pagina, "tamanhoPagina": 50})
        if j is None:
            if pagina == 1:
                return {"verificado": False, "parcial": False, "itens": [],
                        "motivo": "PNCP /contratos indisponível"}
            return {"verificado": False, "parcial": True, "itens": itens,
                    "motivo": f"PNCP /contratos: página {pagina} de {total} falhou — conjunto incompleto"}
        data = j.get("data") or []
        itens.extend(_simplificar_contrato_pcrj(it) for it in data)
        total = j.get("totalPaginas") or 1
        if pagina >= total or not data:
            break
        pagina += 1
        await asyncio.sleep(0.3)
    return {"verificado": True, "parcial": False, "itens": itens, "motivo": None}


async def coletar_contratacoes_municipio_rio(data_ini: str, data_fim: str,
                                             modalidades: Optional[list[int]] = None) -> dict:
    """Contratações publicadas do MUNICÍPIO do Rio (uf=RJ + codigoMunicipioIbge).

    POR QUE por IBGE: descobre TODOS os órgãos municipais (secretarias, COMLURB,
    RioSaúde etc.) sem lista manual de CNPJs.
    """
    itens: list[dict] = []
    vistos: set[str] = set()
    falhas_pag1 = 0
    furos: list[str] = []          # modalidade/página que falhou com dado já colhido → parcial
    for mod in (modalidades or MODALIDADES_TODAS):
        pagina = 1
        while True:
            j = await _consulta_retry("/contratacoes/publicacao", {
                "dataInicial": data_ini, "dataFinal": data_fim, "uf": "RJ",
                "codigoMunicipioIbge": MUNICIPIO_RIO_IBGE,
                "codigoModalidadeContratacao": mod,
                "pagina": pagina, "tamanhoPagina": 50})
            if j is None:
                if pagina == 1:
                    falhas_pag1 += 1
                furos.append(f"modalidade {mod} página {pagina}")
                break
            data = j.get("data") or []
            for it in data:
                cid = it.get("numeroControlePNCP")
                if cid and cid not in vistos:
                    vistos.add(cid)
                    itens.append(_simplificar_contratacao(it))
            if pagina >= (j.get("totalPaginas") or 1) or not data:
                break
            pagina += 1
            await asyncio.sleep(0.3)
    if falhas_pag1 == len(modalidades or MODALIDADES_TODAS):
        return {"verificado": False, "parcial": False, "itens": [], "motivo": "PNCP /contratacoes indisponível"}
    if furos:
        return {"verificado": False, "parcial": True, "itens": itens,
                "motivo": "PNCP /contratacoes: falhou " + "; ".join(furos[:5]) + " — conjunto incompleto"}
    return {"verificado": True, "parcial": False, "itens": itens, "motivo": None}


# ---------------------------------------------------------------------------
# Termos aditivos (api/pncp/v1) — o valor/prazo que o aditivo mudou
# ---------------------------------------------------------------------------

def _parse_termo(t: dict) -> dict:
    return {
        "sequencial_termo": t.get("sequencialTermoContrato"),
        "numero_termo": t.get("numeroTermoContrato"),
        "objeto": t.get("objetoTermoContrato"),
        "valor_acrescido": t.get("valorAcrescido"),
        "valor_global": t.get("valorGlobal"),
        "prazo_aditado_dias": t.get("prazoAditadoDias"),
        "vigencia_fim": t.get("dataVigenciaFim"),
        "qualif_acrescimo": t.get("qualificacaoAcrescimoSupressao"),
        "qualif_vigencia": t.get("qualificacaoVigencia"),
        "qualif_reajuste": t.get("qualificacaoReajuste"),
        "fundamento_legal": t.get("fundamentoLegal"),
        # a fonte entrega, e a casa jogava fora: sem `dataAssinatura` não se mede aditivo precoce
        # (o sinal da CGE no caso SECID), sem `tipoTermoContratoNome` a natureza vem só do objeto,
        # e sem `processo` não há ponte para os autos.
        "data_assinatura": t.get("dataAssinatura"),
        "tipo_termo": t.get("tipoTermoContratoNome"),
        "processo": t.get("processo"),
    }


def _gravar_termos(con, ncp: str, termos: list[dict]) -> None:
    """O ÚNICO gravador de `contrato_aditivo`. Eram três cópias deste INSERT (aditivos avulsos, Prefeitura,
    Estado); quando entraram as colunas data_assinatura/tipo_termo/processo, uma delas quase ficou para
    trás — o defeito clássico de vários escritores para a mesma tabela."""
    for row in termos:
        con.execute(
            """INSERT INTO contrato_aditivo (numero_controle_pncp, sequencial_termo,
                 numero_termo, objeto, valor_acrescido, valor_global, prazo_aditado_dias,
                 vigencia_fim, qualif_acrescimo, qualif_vigencia, qualif_reajuste, fundamento_legal,
                 data_assinatura, tipo_termo, processo)
               VALUES (:ncp,:sequencial_termo,:numero_termo,:objeto,:valor_acrescido,:valor_global,
                 :prazo_aditado_dias,:vigencia_fim,:qualif_acrescimo,:qualif_vigencia,:qualif_reajuste,
                 :fundamento_legal,:data_assinatura,:tipo_termo,:processo)
                   ON CONFLICT(numero_controle_pncp, sequencial_termo) DO UPDATE SET
                     numero_termo=COALESCE(excluded.numero_termo, numero_termo),
                     objeto=COALESCE(excluded.objeto, objeto),
                     valor_acrescido=COALESCE(excluded.valor_acrescido, valor_acrescido),
                     valor_global=COALESCE(excluded.valor_global, valor_global),
                     prazo_aditado_dias=COALESCE(excluded.prazo_aditado_dias, prazo_aditado_dias),
                     vigencia_fim=COALESCE(excluded.vigencia_fim, vigencia_fim),
                     data_assinatura=COALESCE(excluded.data_assinatura, data_assinatura),
                     tipo_termo=COALESCE(excluded.tipo_termo, tipo_termo),
                     processo=COALESCE(excluded.processo, processo)""",
            {**row, "ncp": ncp})


async def coletar_aditivos(con, numero_controle_pncp: str) -> int:
    """'CNPJ-2-SEQ/ANO' → grava termos em contrato_aditivo. Idempotente. Leitura que falhou não grava
    nada e devolve 0 (o chamador, `tools/contratos_parecer`, não usa o número)."""
    pr = _parse_id_pncp(numero_controle_pncp)
    if not pr:
        return 0
    ok, termos = await _termos_medidos(*pr)
    if not ok:
        logger.warning("termos de %s: PNCP não respondeu — nada gravado", numero_controle_pncp)
        return 0
    _gravar_termos(con, numero_controle_pncp, termos)
    con.commit()
    return len(termos)


async def _termos_medidos(cnpj: str, ano, seq) -> tuple[bool, list[dict]]:
    """Termos aditivos de um contrato (api/pncp/v1), separando "sem termos" (200 vazio / 204) de "não
    consegui ler" — (False, []). A leitura antiga devolvia [] nos dois casos, e a coleta do ESTADO
    marcava o contrato como CHECADO com 0 aditivos numa falha de rede: nunca mais era relido."""
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{PNCP_BASE}/orgaos/{cnpj}/contratos/{ano}/{seq}/termos",
                            headers={"User-Agent": "JFN-Compliance/2.0"})
    except httpx.HTTPError as exc:
        logger.debug("termos %s/%s/%s: %s", cnpj, ano, seq, exc)
        return False, []
    if r.status_code == 204:
        return True, []
    if r.status_code != 200:
        return False, []
    try:
        corpo = r.json() or []
    except ValueError:
        return False, []
    if not isinstance(corpo, list) or not all(isinstance(t, dict) for t in corpo):
        return False, []   # 200 fora do formato: não é "sem termos" — e não derruba a rodada inteira
    return True, [_parse_termo(t) for t in corpo]


# Aditivo nasce durante a vigência: contrato em vigor (ou vencido há até 90 dias) volta à fila todo mês. Lido uma vez só,
# 7 de 120 contratos sorteados em 25/12/2026 tinham no PNCP termo que a base não conhecia.
_TERMOS_A_LER = ("(COALESCE(aditivos_checados,0)=0 OR (COALESCE(vigencia_fim,'9999') >= date('now','-90 days') "
                 "AND COALESCE(aditivos_em,'') < date('now','-30 days')))")
_ORDEM_TERMOS = "ORDER BY COALESCE(aditivos_checados,0), COALESCE(aditivos_em,''), "


async def coletar_termos_municipio(con, limite: int = 600, pausa: float = 0.3,
                                   so_declarados: bool = False) -> dict:
    """Termos aditivos dos contratos da PREFEITURA DO RIO (esfera municipal-rio) ainda não
    consultados. Até 2026-11-19 só o Estado tinha esta fase: dos 2.588 contratos municipais, 216
    declaravam aditivo e 6 tinham termo na base — e o feed municipal do PNCP NUNCA atualiza o valor
    global, então o D11 da Prefeitura era cego por construção. Grava em `contrato_aditivo` (mesmo
    gravador de `coletar_aditivos`) e marca `aditivos_checados=1` SÓ quando a leitura foi medida.
    Não reescreve `valor_global`: o veredito vem dos termos (`limites_aditivo.avaliar_contrato`).
    `so_declarados` prioriza quem o PNCP já diz ter aditivo; sem ele, varre todos os pendentes
    (o contador `num_aditivos` do feed é o mesmo que nunca atualiza o global)."""
    from compliance_agent.pcrj.esfera import classificar_esfera
    from compliance_agent.pcrj.gastos_db import init_schema
    init_schema(con)
    alvo = [o[0] for o in con.execute(
        "SELECT DISTINCT orgao_cnpj, COALESCE(orgao_nome,'') FROM pcrj_contratos "
        "WHERE orgao_cnpj IS NOT NULL").fetchall()
        if classificar_esfera(o[1], o[0]) == "municipal-rio"]
    tot = {"consultados": 0, "com_termo": 0, "termos": 0, "falhas": 0, "pendentes": 0}
    if not alvo:
        return tot
    marcas = ",".join("?" * len(alvo))
    pend = [r[0] for r in con.execute(
        f"SELECT numero_controle_pncp FROM pcrj_contratos WHERE orgao_cnpj IN ({marcas}) "
        f"AND {_TERMOS_A_LER} "
        + ("AND COALESCE(num_aditivos,0)>0 " if so_declarados else "")
        + _ORDEM_TERMOS + "COALESCE(num_aditivos,0) DESC, data_assinatura DESC LIMIT ?",
        (*alvo, limite))]
    tot["pendentes"] = len(pend)
    for ncp in pend:
        pr = _parse_id_pncp(ncp)
        if not pr:
            tot["falhas"] += 1
            continue
        ok, termos = await _termos_medidos(*pr)
        if not ok:
            tot["falhas"] += 1          # fica pendente: a próxima rodada tenta de novo
            await asyncio.sleep(pausa)
            continue
        _gravar_termos(con, ncp, termos)
        con.execute("UPDATE pcrj_contratos SET aditivos_checados=1, aditivos_em=datetime('now'), num_aditivos=? "
                    "WHERE numero_controle_pncp=?", (len(termos), ncp))
        tot["consultados"] += 1
        tot["com_termo"] += bool(termos)
        tot["termos"] += len(termos)
        con.commit()                    # antes da rede: a transação aberta trava a escrita do sistema inteiro
        await asyncio.sleep(pausa)
    con.commit()
    return tot


# ---------------------------------------------------------------------------
# Contratos ESTADUAIS + aditivos (PNCP) — alimenta o detector de aditivos e o art. 9
# ---------------------------------------------------------------------------

# Entes estaduais do RJ no PNCP (esfera E). A lista base cobre os grandes; em runtime
# unimos com o que o pncp_ente já conhece (cresce sozinho a cada coleta de resultados).
_ENTES_ESTADO_BASE = {
    CNPJ_ESTADO_RJ: "ESTADO DO RIO DE JANEIRO",         # Executivo (todas as secretarias, por unidade)
    "28538734000148": "TRIBUNAL DE JUSTICA DO RJ",
    "31443526000170": "DEFENSORIA PUBLICA DO RJ",
    "28305936000140": "MINISTERIO PUBLICO DO RJ",
    "30051023000196": "TRIBUNAL DE CONTAS DO RJ",
    "33540014000157": "UNIVERSIDADE DO ESTADO DO RJ",   # UERJ
    "32855236000104": "SECRETARIA DE ESTADO DE POLICIA CIVIL",
}


def _entes_estado(con) -> list[str]:
    cnpjs = set(_ENTES_ESTADO_BASE)
    try:
        cnpjs |= {r[0] for r in con.execute("SELECT cnpj FROM pncp_ente WHERE esfera_id='E'")}
    except Exception:
        pass
    return sorted(c for c in cnpjs if c and len(c) == 14)


def _meses_iso(ano_ini: int, mes_ini: int, ano_fim: int, mes_fim: int):
    a, m = ano_ini, mes_ini
    while (a, m) <= (ano_fim, mes_fim):
        ult = 28
        for d in (31, 30, 29):
            try:
                date(a, m, d); ult = d; break
            except ValueError:
                continue
        yield f"{a}{m:02d}01", f"{a}{m:02d}{ult:02d}"
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)


def _upsert_contrato_estado(con, c: dict) -> None:
    c = {**c, "fonte": "pncp_estado"}
    cols = ["numero_controle_pncp", "numero_compra", "ano", "orgao_cnpj", "orgao_nome", "unidade",
            "fornecedor_documento", "fornecedor_nome", "tipo", "objeto", "valor_inicial",
            "valor_global", "data_assinatura", "vigencia_ini", "vigencia_fim", "num_aditivos", "fonte"]
    reg = {k: c.get(k) for k in cols}
    # não sobrescreve valor_global/num_aditivos já enriquecidos pelos termos (aditivos_checados=1)
    sets = ",".join(f"{k}=excluded.{k}" for k in cols
                    if k not in ("numero_controle_pncp", "valor_global", "num_aditivos"))
    con.execute(
        f"INSERT INTO pcrj_contratos ({','.join(cols)}) VALUES ({','.join(':'+k for k in cols)}) "
        f"ON CONFLICT(numero_controle_pncp) DO UPDATE SET {sets}", reg)


async def coletar_contratos_estado(con, ano_ini: int = 2021, mes_ini: int = 1,
                                   ano_fim: int | None = None, mes_fim: int | None = None,
                                   limite_termos: int = 4000, pausa: float = 0.3,
                                   so_aditivos: bool = False) -> dict:
    """Coleta contratos dos ENTES ESTADUAIS do RJ no PNCP (fonte='pncp_estado') e, para os que ainda
    não foram checados, busca os TERMOS ADITIVOS — grava em contrato_aditivo e atualiza valor_global +
    num_aditivos em pcrj_contratos (a variação real do valor, base do detector de aditivos). Serial e
    educado (pausas, backoff no _consulta_retry). Resumível: só re-checa aditivos onde falta.
    `so_aditivos=True` PULA a fase 1 (contratos) e roda só a fase 2 sobre os já coletados — desacopla
    a fase de aditivos da coleta de contratos (que o PNCP rate-limita depois de muitas chamadas)."""
    from compliance_agent.pcrj.gastos_db import init_schema
    init_schema(con)
    con.execute("CREATE TABLE IF NOT EXISTS pncp_janela_pendente (orgao_cnpj TEXT, ini TEXT, fim TEXT, "
                "falhou_em TEXT, PRIMARY KEY (orgao_cnpj, ini, fim))")
    hoje = date.today()
    ano_fim = ano_fim or hoje.year
    mes_fim = mes_fim or hoje.month
    tot = {"contratos": 0, "entes": 0, "aditivos_checados": 0, "termos": 0, "com_acrescimo": 0}

    # ── fase 1: contratos ──────────────────────────────────────────────────
    if not so_aditivos:
        for cnpj in _entes_estado(con):
            tot["entes"] += 1
            # a janela que falhou volta até ser lida inteira: a rotina diária só olha 2 meses e o mês perdido sumia
            devidas = con.execute("SELECT ini, fim FROM pncp_janela_pendente WHERE orgao_cnpj=?", (cnpj,)).fetchall()
            for d_ini, d_fim in dict.fromkeys([*_meses_iso(ano_ini, mes_ini, ano_fim, mes_fim),
                                               *((r[0], r[1]) for r in devidas)]):
                res = await coletar_contratos_pcrj(d_ini, d_fim, cnpj_orgao=cnpj)
                if res.get("verificado"):
                    con.execute("DELETE FROM pncp_janela_pendente WHERE orgao_cnpj=? AND ini=? AND fim=?",
                                (cnpj, d_ini, d_fim))
                else:                               # parcial ou indisponível: o total fica incompleto
                    tot["janelas_incompletas"] = tot.get("janelas_incompletas", 0) + 1
                    con.execute("INSERT OR REPLACE INTO pncp_janela_pendente VALUES (?,?,?,datetime('now'))",
                                (cnpj, d_ini, d_fim))
                for c in res.get("itens", []):
                    if c.get("numero_controle_pncp"):
                        _upsert_contrato_estado(con, c)
                        tot["contratos"] += 1
                con.commit()
                await asyncio.sleep(pausa)

    # ── fase 2: termos aditivos (resumível) ────────────────────────────────
    # pelo ENTE, não pela `fonte`: a coleta semanal da Prefeitura regravou contrato do Estado como 'pncp' e ele saía da fila
    entes = _entes_estado(con)
    pend = [r[0] for r in con.execute(
        f"SELECT numero_controle_pncp FROM pcrj_contratos WHERE orgao_cnpj IN ({','.join('?' * len(entes))}) "
        f"AND {_TERMOS_A_LER} {_ORDEM_TERMOS} data_assinatura DESC LIMIT ?", (*entes, limite_termos))]
    for ncp in pend:
        pr = _parse_id_pncp(ncp)
        if not pr:
            con.execute("UPDATE pcrj_contratos SET aditivos_checados=1 WHERE numero_controle_pncp=?", (ncp,))
            con.commit()
            continue
        ok, termos = await _termos_medidos(*pr)
        if not ok:
            tot["falhas"] = tot.get("falhas", 0) + 1   # fica pendente: a próxima rodada relê
            await asyncio.sleep(pausa)
            continue
        _gravar_termos(con, ncp, termos)
        acresc = 0.0
        vg_max = None
        for row in termos:
            if row.get("valor_acrescido"):
                acresc += row["valor_acrescido"]
            if row.get("valor_global"):
                vg_max = max(vg_max or 0, row["valor_global"])
        # valor global efetivo: PRIORIZA inicial + Σacréscimo (confiável); o valorGlobal do termo
        # às vezes vem com lixo (< inicial) — só o usa se for sanamente MAIOR que o inicial.
        con.execute(
            """UPDATE pcrj_contratos SET num_aditivos=?, aditivos_checados=1, aditivos_em=datetime('now'),
                 valor_global=CASE
                    WHEN ?>0 THEN COALESCE(valor_inicial,0)+?
                    WHEN ?>COALESCE(valor_inicial,0) THEN ?
                    ELSE valor_global END
               WHERE numero_controle_pncp=?""",
            (len(termos), acresc, acresc, vg_max or 0, vg_max or 0, ncp))
        tot["aditivos_checados"] += 1
        tot["termos"] += len(termos)
        if acresc > 0 or (vg_max or 0) > 0:
            tot["com_acrescimo"] += 1
        con.commit()        # antes da rede: em 25/12/2026 o lote de 100 segurava o banco e derrubava as outras coletas a 1/30
        if tot["aditivos_checados"] % 100 == 0:
            print(f"[contratos-estado] aditivos {tot['aditivos_checados']}/{len(pend)} · "
                  f"{tot['com_acrescimo']} com acréscimo", flush=True)
        await asyncio.sleep(pausa)
    con.commit()
    return tot


if __name__ == "__main__":
    import json
    import sys
    from compliance_agent.coleta_lock import coleta_lock, recusar_opcao_desconhecida
    args = sys.argv[1:]
    recusar_opcao_desconhecida(args, {"--termos-pcrj", "--declarados", "--aditivos", "--incremental"})
    # Este entrypoint escreve no MESMO compliance.db que o fisc_coletar_tudo (que já pega o
    # lock). Sem pegar deste lado, o mutex não serializa nada: o intel-cache das 07:10 atropelou
    # o fisc-refresh em 2026-07-20 e morreu ele próprio em 2026-07-25, ambos com 'database is
    # locked'. 60s de busy_timeout não seguram a janela matinal — 5 min seguram.
    with coleta_lock():
        con = abrir_banco(timeout=300)
        con.execute("PRAGMA busy_timeout=300000")
        if "--termos-pcrj" in args:
            # termos aditivos da Prefeitura do Rio (D11) — resumível, só o que falta consultar
            lim = next((int(a) for a in args if a.isdigit()), 600)
            r = asyncio.run(coletar_termos_municipio(con, limite=lim,
                                                     so_declarados="--declarados" in args))
        elif "--aditivos" in args:
            # SÓ fase 2: termos aditivos sobre os contratos estaduais já coletados (desacopla do rate-limit)
            lim = next((int(a) for a in args if a.isdigit()), 8000)
            r = asyncio.run(coletar_contratos_estado(con, so_aditivos=True, limite_termos=lim))
        elif "--incremental" in args:
            # timer diário: contratos dos 2 meses recentes + fatia de termos p/ completar a cobertura
            hoje = date.today()
            ai, mi = (hoje.year - 1, 12) if hoje.month == 1 else (hoje.year, hoje.month - 1)
            r = asyncio.run(coletar_contratos_estado(con, ano_ini=ai, mes_ini=mi,
                                                     ano_fim=hoje.year, mes_fim=hoje.month, limite_termos=800))
        else:
            ai = int(args[0]) if args and args[0].isdigit() else 2021
            lim = next((int(a) for a in args[1:] if a.isdigit()), 4000)
            r = asyncio.run(coletar_contratos_estado(con, ano_ini=ai, limite_termos=lim))
        con.close()
    print(json.dumps(r, ensure_ascii=False), flush=True)
