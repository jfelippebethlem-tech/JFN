# -*- coding: utf-8 -*-
"""E4 `texto` — texto NATIVO por página + perfil da página e do documento + `transformacao` (plano mestre v2 §3.2 E4;
item O3.4). Absorve a EXTRAÇÃO do `tools/sei_arquivar` (o critério, não o arquivo de saída).

Entrada: `texto:<processo>|<doc_id>|<sha16>` (uma versão BINÁRIA nova do E3; `jobs_da_aquisicao` expande o evento
`capturar/versao_nova`). Payload `{processo, doc_id, sha256, arquivo?}`; sem `arquivo`, o PDF é achado pela aquisição
da versão (`aquisicao.detalhe.outdir` + `manifest.json` do E3) e o sha256 RECALCULADO tem de ser o da versão.

Perfil POR PÁGINA (o mesmo critério do motor da casa, `sei/ocr_docs.paginas_escaneadas` e
`tools/sei_arquivar._pagina_com_imagem_grande` — nada inventado aqui):
  · `escaneada` — camada de texto < `ocr_docs.MIN_CHARS_POR_PAGINA` (40) E imagens cobrindo ≥ 35% da página, ou
    texto desenhado em curvas, ou nenhum texto com tinta na página: é a ÚNICA que vai ao E5 (OCR só onde está vazio);
  · `branca`    — sem texto nenhum e, renderizada, sem tinta (nada a ler; declarado, não é falha);
  · `nativa`    — o resto (texto do próprio PDF: é a verdade, nunca vai ao OCR).
Perfil do DOCUMENTO: nativa | escaneada | branca | mista (páginas de perfis diferentes) | `invalida` — o texto é
tela de WAF ou menu do SEI (marcadores de `lex_sei_leitura`, regra 67 do mapa: "perfil de texto inválido no E4"):
não vira versão de texto (não é conteúdo) e o evento `texto/invalido` pede recaptura.

Saída (ADR-001, PG): `transformacao` (tipo `texto_nativo`, entrada = sha256 do binário, saída = sha256 do texto
composto, motor `pymupdf` + versão, perfil por página e o sha256 do arquivo lateral em `parametros`) e `versoes`
(hash_de `texto`, origem `sei:e4`) quando há texto. Arquivo LATERAL (o texto por página, que não cabe no PG):
`data/sei_texto/<pasta>/<doc>.<sha16>.e4.json` (`JFN_TEXTO_RAIZ`). Páginas compostas separadas por `\\f` (o E8 conta a
página por `\\f`: `fatos.pagina_de`). Idempotente: a mesma entrada com o mesmo motor não duplica (UNIQUE da
transformacao; PK da versão).

Efeito conferido (outro processo): a linha de `transformacao` existe; o lateral existe e o sha256 dele é o gravado;
o PDF RELIDO dá o mesmo perfil por página e o mesmo sha256 de texto; o sha256 do binário é a entrada; a versão de
texto existe quando há texto.

CLI:
    python -m compliance_agent.aplicacao.estagios.texto schema aplicar|verificar [--esquema X]
    python -m compliance_agent.aplicacao.estagios.texto perfil --arquivo x.pdf        # só lê, não grava
    python -m compliance_agent.aplicacao.estagios.texto pendentes --estagio E4|E5|E6|E7  # só lê o PG
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, Estagio, ForaDeAlcance
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import canal_espelho as CE
from compliance_agent.dominio import documento_id as DI
from compliance_agent.dominio import processo_id as PI
from compliance_agent.fluxo.fila import Adiado, Resultado
from compliance_agent.sei import ocr_docs

logger = logging.getLogger(__name__)

VERSAO = "e4-5"                     # 2 (4/12/2026): texto vetorial (sem camada de texto) vai ao OCR, não é «branca»
#                                     3 (23/12/2026): «branca» só com a página renderizada sem tinta; imagem em pedaços soma
#                                     4 (26/12/2026): rodapé do SEI sobre folha digitalizada não é o texto dela
#                                     5 (30/12/2026): nem a chancela do CREA, da junta comercial ou do cartório
ORIGEM = "sei:e4"
TIPO_TRANSFORMACAO = "texto_nativo"
MOTOR = "pymupdf"
MIN_CHARS = ocr_docs.MIN_CHARS_POR_PAGINA                   # 40: abaixo disso a página não tem camada de texto
FRACAO_IMAGEM = ocr_docs._FRACAO_IMAGEM_PAGINA              # 0,35: imagem grande = página escaneada
# 4/12/2026: página impressa da web/SIAFE com o texto em CURVAS (0 caractere, 0 fonte, imagem pequena) era «branca» e
# ninguém a lia — 1.535 documentos (NE, NF, NAD, NL, certidões, ficha do SIGA) em 371 processos. Com traços vetoriais
# ela tem conteúdo: vai ao OCR, que decide. Só é branca a página sem texto, sem imagem grande e sem desenho.
MIN_TRACOS_VETOR = 20
NATIVA, ESCANEADA, BRANCA, MISTA, INVALIDA = "nativa", "escaneada", "branca", "mista", "invalida"
RAIZ_TEXTO_PADRAO = A.RAIZ / "data" / "sei_texto"
ENV_RAIZ_TEXTO = "JFN_TEXTO_RAIZ"
SQL_TEXTO_OCR = A.RAIZ / "deploy" / "vm2" / "postgres" / "texto_ocr_001.sql"
SQL_TEXTO_OCR_002 = A.RAIZ / "deploy" / "vm2" / "postgres" / "texto_ocr_002.sql"   # versão do estágio na chave
SQL_TEXTO_OCR_003 = A.RAIZ / "deploy" / "vm2" / "postgres" / "texto_ocr_003.sql"   # índice arquivamento(sha256)
SQL_TEXTO_OCR_004 = A.RAIZ / "deploy" / "vm2" / "postgres" / "texto_ocr_004.sql"   # índice transformacao(entrada_sha)
SQL_TEXTO_OCR_005 = A.RAIZ / "deploy" / "vm2" / "postgres" / "texto_ocr_005.sql"   # índices arquivamento(sha256) e páginas em branco
QUEBRA = "\f"
_RX_SEGURO = re.compile(r"[^0-9A-Za-z_.#-]+")


# ══ 1. PostgreSQL (o mesmo esquema do E2/E3) ════════════════════════════════════════════════════════════════════
def conectar(dsn: str | None = None, esquema: str | None = None):
    return A.conectar(dsn, esquema)


def aplicar_schema(dsn: str, esquema: str | None = None) -> None:
    """E2/E3 (evidências + aquisição + captura) e depois texto_ocr_001/002/003/004/005 — idempotente, só acrescenta."""
    import psycopg

    from compliance_agent.fluxo.schema import renderizar
    A.aplicar_schema(dsn, esquema)
    with psycopg.connect(dsn, autocommit=True) as c:
        for arq in (SQL_TEXTO_OCR, SQL_TEXTO_OCR_002, SQL_TEXTO_OCR_003, SQL_TEXTO_OCR_004, SQL_TEXTO_OCR_005):
            c.execute(renderizar(arq.read_text(encoding="utf-8"), A.esquema_vigente(esquema)))


def verificar_schema(con) -> list[str]:
    falta = [t for t in ("transformacao", "ocr_numero", "ocr_conferencia", "arquivamento")
             if con.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0] is None]
    return falta


# ══ 2. hashes e arquivo lateral ═════════════════════════════════════════════════════════════════════════════════
def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_texto(t: str) -> str:
    return sha256_bytes(t.encode("utf-8"))


def sha256_arquivo(p: Path) -> str:
    from compliance_agent.aplicacao.estagios.capturar import sha256_arquivo as _s
    return _s(p)


def raiz_texto() -> Path:
    return Path(os.environ.get(ENV_RAIZ_TEXTO) or RAIZ_TEXTO_PADRAO)


def caminho_lateral(processo: str, doc_id: str, sha_binario: str, etapa: str, raiz: Path | None = None) -> Path:
    """`<raiz>/<pasta>/<doc>.<sha16>.<etapa>.json` — chaveado pela VERSÃO binária, não pelo lugar do PDF (o E7 tira o
    PDF da VM; o texto fica)."""
    return (raiz or raiz_texto()) / (PI.pasta(processo) or _RX_SEGURO.sub("_", processo)) / \
        f"{_RX_SEGURO.sub('_', doc_id)}.{sha_binario[:16]}.{etapa}.json"


NO_CANONICO = "vm2"                 # onde o texto mora (§3.5); fora dela o lateral é espelhado / trazido


def lateral_local(gravado: str | None) -> Path | None:
    """O lateral gravado no PG (`parametros.lateral`), NESTE nó. Relativo = à raiz do repo (E4). Absoluto de outro nó
    (E5 no it-campo grava `/home/iterj/JFN-worker/data/sei_texto/...`) = o mesmo `<pasta>/<arquivo>` sob a raiz do texto
    daqui — o lateral é sempre `<raiz>/<pasta>/<arquivo>` (`caminho_lateral`). 4/12/2026: 267 processos parados em
    «lateral ausente» na VM-1 e na VM-2 tinham o lateral espelhado, só com o caminho do outro nó."""
    if not gravado:
        return None
    p = Path(gravado)
    if not p.is_absolute():
        return A.RAIZ / p
    return p if p.exists() else raiz_texto() / p.parent.name / p.name


def gravar_planilha(pdf: Path, ex: dict, lateral_e4: Path) -> Path | None:
    """24/12/2026: a planilha grande remontada linha a linha (`sei/planilha_linhas.py`), num lateral ao lado do E4. O texto do
    E4 não muda; PDF que o remontador não abre fica só com ele, avisado no log. O que o remontador leu e não é tabela fica
    marcado (`marca_nao_e_planilha`): sem isso voltava à lista das que faltam em toda rodada (25/12/2026)."""
    from pymupdf.mupdf import FzErrorBase
    from compliance_agent.sei import pacote as PC
    from compliance_agent.sei import planilha_linhas as PL
    if ex.get("chars", 0) < PL.MIN_CHARS or ex.get("invalido"):
        return None
    try:
        # Excel e Word: o extrator de Office já deu a linha inteira, células por « | ». Pacote (26/12/2026: saía daqui calado, sem
        # planilha e sem marca, 115 em 2 dias): o PDF derivado, o mesmo que o E4 leu, com Excel e PDF em páginas diferentes
        tab = PL.remontar(PC.documento(pdf), [p["texto"] for p in ex.get("paginas") or []]) if ex.get("pacote") else \
            PL.remontar(PC.documento(pdf)) if _eh_pdf(pdf) else PL.montar(PL.de_office(p["texto"] for p in ex.get("paginas") or []))
    except (OSError, RuntimeError, ValueError, IndexError, FzErrorBase) as e:   # 29/12/2026: folha danificada derrubava o texto já lido
        logging.getLogger(__name__).warning("%s: planilha não remontada (%s: %s)", pdf.name, type(e).__name__, str(e)[:120])
        return None
    if tab is None:
        if _eh_pdf(pdf) or ex.get("paginas"):        # Office sem as páginas do E4 não foi lido: não é resposta
            gravar_lateral(marca_nao_e_planilha(lateral_e4), {"versao": PL.VERSAO, "texto_sha": ex["texto_sha"]})
        return None
    p = _lateral_da_planilha(lateral_e4)
    gravar_lateral(p, tab | {"texto_sha": ex["texto_sha"]})
    return p


def _lateral_da_planilha(lateral_e4: Path) -> Path:
    return lateral_e4.with_name(lateral_e4.name.removesuffix(".e4.json") + ".tab.json")


def marca_nao_e_planilha(lateral_e4: Path) -> Path:
    """Leva a versão do remontador no nome: regra nova, documento relido."""
    from compliance_agent.sei import planilha_linhas as PL
    return lateral_e4.with_name(f"{lateral_e4.name.removesuffix('.e4.json')}.nao-planilha-{PL.VERSAO}.json")


def planilha_de(e4: dict | None, chars: int) -> str | None:
    """O texto da planilha remontada deste E4, ou None (documento pequeno, não planilha ou ainda não remontado)."""
    from compliance_agent.sei import planilha_linhas as PL
    par = (e4 or {}).get("parametros") or {}
    if chars < PL.MIN_CHARS or (p := lateral_local(par.get("lateral"))) is None:
        return None
    lat = ler_lateral(_lateral_da_planilha(p))
    return lat[0].get("texto") if lat and lat[0].get("texto_sha") == e4.get("saida_sha") else None


def planilha_do_documento(processo: str, doc_id: str, titulo: str, sha_lido: str) -> str | None:
    """A planilha remontada de um documento sem o PG à mão (dossiê): a do E4 cujo texto normalizado tem ESTE sha."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    modelo = caminho_lateral(processo, doc_id, "0" * 64, "tab")
    padrao = modelo.name.replace("0" * 16, "*")
    nomes = {x.name for x in modelo.parent.glob(padrao)} | {n for n in nomes_no_frio(modelo.parent) if fnmatch.fnmatchcase(n, padrao)}
    for tab in (modelo.with_name(n) for n in sorted(nomes)):
        e4, lat = ler_lateral(tab.with_name(tab.name.removesuffix(".tab.json") + ".e4.json")), ler_lateral(tab)
        if e4 and lat and sha256_texto(t := texto_composto(e4[0])) == lat[0].get("texto_sha") \
                and E8._sha(E8.normalizar_texto(t, titulo)[0]) == sha_lido:
            return lat[0].get("texto")
    return None


def _espelho_texto(p: Path) -> tuple[str, str] | None:
    """(host, caminho remoto) do lateral na VM-2, ou None se não se aplica (sem JFN_TEXTO_ESPELHO, ou `p` fora da
    raiz do texto). 26/11/2026: o E5 rodava no it-campo e o E6 na VM-2 caía em quarentena «sem lateral do E5»."""
    destino = os.environ.get("JFN_TEXTO_ESPELHO")
    if not destino:
        return None
    try:
        rel = p.resolve().relative_to(raiz_texto().resolve())
    except ValueError:
        return None
    host, _, base = destino.partition(":")
    return host, f"{base.rstrip('/')}/{rel.as_posix()}"


def gravar_local(p: Path, dados: dict) -> str:
    """Grava atômico (tmp + rename) neste disco e devolve o sha256 do que ficou."""
    p.parent.mkdir(parents=True, exist_ok=True)
    corpo = json.dumps(dados, ensure_ascii=False, sort_keys=True).encode("utf-8")
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    tmp.write_bytes(corpo)
    os.replace(tmp, p)
    return sha256_bytes(corpo)


def espelhar_varios(arquivos: list[Path], trazer: bool = False) -> bool:
    """Leva (ou traz) vários laterais numa conexão só. 27/12/2026: o OCR abria duas por página, a 7–9 s cada (90 páginas =
    25 min, placa parada). True = foi e voltou; o que não existe lá fica faltando aqui, e quem pediu vê pelo arquivo."""
    alvo = _espelho_texto(raiz_texto()) if arquivos and os.environ.get("JFN_NO") not in (None, NO_CANONICO) else None
    if not alvo:
        return False
    raiz = raiz_texto().resolve()
    lista = "".join(f"{p.resolve().relative_to(raiz).as_posix()}\n" for p in arquivos if p.resolve().is_relative_to(raiz))
    if not lista:
        return False
    la, aqui = f"{alvo[0]}:{alvo[1].removesuffix('/.')}/", f"{raiz}/"
    r = subprocess.run(["rsync", "--checksum", "--timeout=60", "--files-from=-", *((la, aqui) if trazer else (aqui, la))],
                       input=lista, capture_output=True, text=True, timeout=600)
    if r.returncode not in ((0, 23) if trazer else (0,)):          # 23 = parte da lista não existe lá
        logger.warning("%s de %d lateral(is) falhou (rsync rc=%s): %s", "busca" if trazer else "cópia", len(arquivos),
                    r.returncode, r.stderr[-200:])
        return False
    return True


_CANAL: CE.Canal | None = None
_RSYNC_DE_REDE = frozenset({10, 12, 30, 35, 255})      # conexão recusada, cortada ou no tempo; o resto é defeito (disco, permissão)


def manter_canal_aberto() -> None:
    """Neste processo os laterais seguem por um canal só. Para quem atende muitos documentos seguidos (`fluxo.corrente`)."""
    global _CANAL
    _CANAL = _CANAL or CE.Canal()


def gravar_lateral(p: Path, dados: dict) -> str:
    """Grava aqui e, fora da VM-2 (JFN_NO), espelha o lateral nela — o estágio seguinte pode rodar lá; sem espelho
    conferido não conta: rede fora devolve o job à fila (`TextoIndisponivel`), outra falha é RuntimeError."""
    sha = gravar_local(p, dados)
    alvo = _espelho_texto(p) if os.environ.get("JFN_NO") not in (None, NO_CANONICO) else None
    if alvo and not (_CANAL and _CANAL.enviar(*alvo, p.read_bytes())):
        r = subprocess.run(["rsync", "--checksum", "--mkpath", "--timeout=60", str(p), f"{alvo[0]}:{alvo[1]}"],
                           capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise (TextoIndisponivel if r.returncode in _RSYNC_DE_REDE else RuntimeError)(
                f"lateral {p.name} não espelhado em {alvo[0]} (rsync rc={r.returncode}): {r.stderr[-200:]}")
    return sha


# 26/12/2026: texto parado sai da VM-2 para o HD2 em pacote por processo (`tools/zelador`). Antes de apagar, o zelador
# anota o nome neste arquivo, na própria pasta. Quem não acha o texto olha aqui: anotado = traz de volta; não anotado = nunca
# houve. Custa um `open` só quando o arquivo falta; o caminho de quem existe não muda.
NO_FRIO = ".no_frio"
PASTA_DEDUP = "_dedup_imagem"         # leituras de OCR por imagem: vivas, nunca saem para o frio


class TextoIndisponivel(Adiado):
    """O texto existe e está guardado, mas não veio agora. Espera (o job volta à fila), nunca «documento sem texto»."""


def nomes_no_frio(pasta: Path) -> set[str]:
    try:
        return set((pasta / NO_FRIO).read_text(encoding="utf-8").splitlines())
    except FileNotFoundError:
        return set()


def anotar_no_frio(pasta: Path, nomes: list[str]) -> None:
    if novos := sorted(set(nomes) - nomes_no_frio(pasta)):
        with open(pasta / NO_FRIO, "a", encoding="utf-8") as f:
            f.write("".join(f"{n}\n" for n in novos))
            f.flush()
            os.fsync(f.fileno())


def existe_lateral(p: Path) -> bool:
    return p.exists() or p.name in nomes_no_frio(p.parent)


def _repor_aqui(p: Path) -> None:
    """Traz o texto e os vizinhos do processo de volta ao lugar, pela porta única."""
    from compliance_agent import armazenamento as AR
    try:
        AR.obter(p, restaurar=True)
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as e:
        raise TextoIndisponivel(f"{p.parent.name}/{p.name}: texto guardado no frio não voltou agora "
                                f"({type(e).__name__}: {str(e)[:160]})") from e


def corpo_lateral(gravado: str) -> bytes:
    """Os bytes do lateral gravado no PG, deste disco ou do frio (`.no_frio`). OSError = não está neste nó."""
    p = lateral_local(gravado)
    try:
        return p.read_bytes()
    except OSError:
        if p.name not in nomes_no_frio(p.parent):
            raise
    _repor_aqui(p)
    return p.read_bytes()


def _repor_na_vm2(alvo: tuple[str, str]) -> None:
    """Pede à VM-2 que traga o texto de volta ao lugar dela: um download serve a todos os nós."""
    host, remoto = alvo
    repo, _, rel = remoto.rpartition("/data/sei_texto/")
    cmd = (f"cd {shlex.quote(repo)} && PYTHONPATH=. nice .venv/bin/python -m compliance_agent.armazenamento obter "
           f"\"$PWD\"/{shlex.quote('data/sei_texto/' + rel)} --restaurar")
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, cmd],
                           capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired as e:
        raise TextoIndisponivel(f"{rel}: a {host} não trouxe o texto do frio em 900 s") from e
    if r.returncode != 0:
        raise TextoIndisponivel(f"{rel}: texto guardado no frio não voltou agora ({host} rc={r.returncode}: "
                                f"{(r.stderr or '').strip()[-160:]})")


def _rsync_lateral(alvo: tuple[str, str], destino: Path):
    return subprocess.run(["rsync", "--checksum", "--timeout=60", f"{alvo[0]}:{alvo[1]}", str(destino)],
                          capture_output=True, text=True, timeout=180)


def _marca_do_espelho(alvo: tuple[str, str], p: Path) -> bool:
    """O texto que o espelho não tem está anotado como guardado? Espelho que não responde não é resposta."""
    r = subprocess.run(["rsync", "--checksum", "--timeout=60", f"{alvo[0]}:{alvo[1].rpartition('/')[0]}/{NO_FRIO}",
                        str(p.with_name(NO_FRIO))], capture_output=True, text=True, timeout=180)
    if r.returncode not in (0, 23):                       # 23 = o arquivo não existe lá
        raise TextoIndisponivel(f"{p.parent.name}/{p.name}: {alvo[0]} não respondeu (rsync rc={r.returncode})")
    return p.name in nomes_no_frio(p.parent)


def renovar_lateral(p: Path, sha: str | None) -> tuple[dict, str] | None:
    """O lateral `p` cujo sha256 é `sha`, buscado no espelho quando a cópia DESTE nó é outra. None = o espelho também não
    a tem. 23/12/2026: outro nó refez o texto, o PG e o espelho mudaram e o it-campo seguiu lendo a cópia velha («não
    confere com o sha256») — `ler_lateral` só vai ao espelho quando o arquivo NÃO existe. Só troca a cópia se conferir."""
    alvo = _espelho_texto(p) if sha and os.environ.get("JFN_NO") != NO_CANONICO else None
    if not alvo:
        return None
    novo = p.with_name(p.name + f".novo{os.getpid()}")
    try:
        _rsync_lateral(alvo, novo)
        if not novo.exists() and _marca_do_espelho(alvo, p):
            _repor_na_vm2(alvo)
            _rsync_lateral(alvo, novo)
            if not novo.exists():
                raise TextoIndisponivel(f"{p.parent.name}/{p.name}: voltou do frio na {alvo[0]}, mas não chegou aqui")
        if not novo.exists() or sha256_bytes(novo.read_bytes()) != sha:
            return None
        os.replace(novo, p)
    finally:
        novo.unlink(missing_ok=True)
    return ler_lateral(p)


def ler_lateral(p: Path) -> tuple[dict, str] | None:
    try:
        corpo = p.read_bytes()
    except OSError:
        alvo = _espelho_texto(p) if os.environ.get("JFN_NO") != NO_CANONICO else None
        if alvo:
            p.parent.mkdir(parents=True, exist_ok=True)
            _rsync_lateral(alvo, p)
            if not p.exists() and p.parent.parent.name != PASTA_DEDUP and _marca_do_espelho(alvo, p):
                _repor_na_vm2(alvo)
                _rsync_lateral(alvo, p)
                if not p.exists():
                    raise TextoIndisponivel(f"{p.parent.name}/{p.name}: voltou do frio na {alvo[0]}, mas não chegou aqui")
        elif p.name in nomes_no_frio(p.parent):
            _repor_aqui(p)
        try:
            corpo = p.read_bytes()
        except OSError:
            return None
    try:
        return json.loads(corpo.decode("utf-8")), sha256_bytes(corpo)
    except ValueError:
        return None


# ══ 3. extração e perfil (puro) ═════════════════════════════════════════════════════════════════════════════════
def _fracao_imagem(pg) -> float:
    """Parte da página coberta por imagem. 23/12/2026: era a da MAIOR imagem; digitalização gravada em tiras ou fotos lado
    a lado ficavam abaixo do piso. A soma (teto 1) vale para os dois casos."""
    import pymupdf as fitz
    area = abs(pg.rect) or 1.0
    return min(1.0, sum(abs(fitz.Rect(im["bbox"]) & pg.rect) / area for im in pg.get_image_info()))


TRACOS_DEMAIS = 5_000


def contar_tracos(pg) -> int:
    """Quantos traços vetoriais a página tem. `get_drawings` monta cada um em objetos: a planta de engenharia de uma página
    (330001/000568/2025, 300 mil traços) passava de 1,2 GB e o job morria no teto; o registro de caixas gasta 140 MB."""
    n = sum(1 for tipo, *_ in pg.get_bboxlog() if tipo in ("fill-path", "stroke-path"))
    return n if n > TRACOS_DEMAIS else len(pg.get_drawings())


def tem_tinta(pg) -> bool:
    """A página renderizada mostra alguma coisa (pixel mais escuro que cinza-claro). 23/12/2026 MEDIDO: de 160 documentos
    dados por «em branco» em 85 processos barrados, 145 tinham conteúdo — cronograma, relatório fotográfico, proposta."""
    import pymupdf as fitz
    folha = pg.rect if not pg.get_text("text").strip() else pg.rect & (pg.rect + (0, 0, 0, -0.05 * pg.rect.height))   # sem o rodapé
    px = pg.get_pixmap(dpi=100, colorspace=fitz.csGRAY, clip=folha)
    return min(px.samples, default=255) < 200


def perfil_pagina(texto: str, fracao_imagem: float, tracos: int = 0, tinta: bool = False) -> str:
    chars = len(ocr_docs.texto_proprio(texto))
    if chars < MIN_CHARS and (fracao_imagem >= FRACAO_IMAGEM or tracos >= MIN_TRACOS_VETOR):
        return ESCANEADA
    if chars < ocr_docs.MAX_CARIMBO and fracao_imagem >= ocr_docs.FRACAO_FOLHA:
        return ESCANEADA
    if chars == 0 and tinta:
        return ESCANEADA
    if not (texto or "").strip():
        return BRANCA
    return NATIVA


_RX_PALAVRA = re.compile(r"[A-Za-zÀ-ú]{4,}")
_VOGAIS = frozenset("aeiouáéíóúâêôãõàAEIOUÁÉÍÓÚÂÊÔÃÕÀ")
EMBARALHADO_FRACAO, EMBARALHADO_DISTINTOS = 0.03, 8


_RX_CONTROLE = re.compile(r"[\x00-\x08\x0e-\x1f]")       # no texto legível, está no lugar do espaço («MINISTÉRIO\x03DA\x03FAZENDA»)

_RX_CONTROLE_ENTRE = re.compile(r"(?<=[A-Za-zÀ-ú])[\x00-\x08\x0e-\x1f](?=[A-Za-zÀ-ú])")


def a_reler(texto: str) -> bool:
    """Página gravada antes de 23/12/2026 com a letra embaralhada ou com símbolo invisível ENTRE palavras (no cabeçalho do
    Diário Oficial ele não separa palavra nenhuma: 11 mil documentos que não vale reler)."""
    return embaralhado(texto) or len(_RX_CONTROLE_ENTRE.findall(texto or "")) >= 5


def cortado_no_teto_antigo(ex: dict) -> bool:
    """A extração parou nas 60 mil letras do teto da planilha até 23/12/2026 14h28. A VERSAO não mudou com o teto: 71 documentos
    da «e4-3» saíram cortados, e a releitura devolvia o mesmo texto cortado por ser «já feita»."""
    return any(59_990 <= len(p["texto"] or "") <= 60_000 for p in ex["paginas"])


def embaralhado(texto: str) -> bool:
    """A letra do PDF sem tabela de caracteres sai como símbolo inválido («\\x00\\x01\\x02…»): na tela o documento é legível,
    no texto não há uma palavra. 23/12/2026: ~0,3% das páginas «nativas» eram isso, e ninguém as mandava ao OCR. Ícone de
    site, marcador de lista e o cabeçalho do Diário Oficial (só o título embaralhado) têm palavras de verdade e ficam."""
    q = (texto or "").strip()[:20_000]
    if len(q) < MIN_CHARS:
        return False
    ruins = [c for c in q if c == "\ufffd" or (ord(c) < 32 and c not in "\n\r\t\f\v") or 127 <= ord(c) < 160
             or 0xE000 <= ord(c) <= 0xF8FF
             or 0x100 <= ord(c) <= 0x24F or 0x3E2 <= ord(c) <= 0x3EF]      # 27/12/2026: a fonte que troca letra por letra («ƉƌŽĐĞĚŝŵĞŶƚŽ ϭϮͬϮϬϮϱ»)
    if len(ruins) < EMBARALHADO_FRACAO * len(q) or (len(set(ruins)) < EMBARALHADO_DISTINTOS and len(ruins) < 0.3 * len(q)):
        return False
    # palavra de verdade tem 4 letras ou mais e um terço de vogais; o embaralhado quase não forma nenhuma
    reais = sum(len(p) for p in _RX_PALAVRA.findall(q) if 0.3 <= sum(c in _VOGAIS for c in p) / len(p) <= 0.75)
    return reais < (0.25 if len(ruins) > 0.1 * len(q) else 0.1) * len(q)


# Mudou `invalido` ou `_juntado`? Mudar a data: a triagem (R15) relê sozinha, uma vez, tudo que a regra anterior descartou.
REGRA_INVALIDO = "2026-12-30"


def invalido(texto: str, eh_pdf: bool = False) -> str:
    """Motivo se o texto é tela de WAF ou menu do SEI (não é conteúdo de documento); '' se não. PDF juntado ao processo
    é documento mesmo quando é o print de um «página não encontrada» ou de uma tela do SEI (o servidor o juntou): nele
    só a página do firewall conta."""
    from compliance_agent import lex_sei_leitura as L
    if eh_pdf and not any(m in (texto or "").lower() for m in L._FIREWALL):
        return ""
    amostra = {"texto": texto or ""}
    if eh_pdf:
        return L._bloqueio_rede(amostra)
    return L._bloqueio_rede(amostra) or L._eh_interface_sei(amostra)


def perfil_documento(paginas: list[dict], motivo_invalido: str = "") -> str:
    if motivo_invalido:
        return INVALIDA
    tipos = {p["perfil"] for p in paginas}
    if not tipos:
        return BRANCA
    return tipos.pop() if len(tipos) == 1 else MISTA


# 5/12/2026: o PyMuPDF DIAGRAMA o HTML inteiro antes da 1ª página — um HTML do SEI de 4,6 MB passava de 31 min
# (rc=124, 3 jobs do E4 na quarentena). Acima disto o HTML é lido pelo lxml (1 página); abaixo nada muda.
HTML_GRANDE_BYTES = 1_000_000
MAX_OFFICE = 3_000_000               # 23/12/2026: com 60 mil, a planilha de medição perdia o fim sem aviso


# .doc que o antiword não lê (24/12/2026: gravado pelo WPS, 26.813 letras no LibreOffice, que só a VM-1 tem). A marca leva
# o trabalho para lá pela triagem da quarentena (R11).
SO_NA_VM1 = "este nó não tem o LibreOffice; só a VM-1 lê"


def _paginas_html(arq: Path) -> list[dict]:
    """O texto do HTML grande como UMA página nativa (sem script/style), sem diagramar. O SEI também entrega planilha e
    documento do Office com extensão .html (o de 4,6 MB era um .xlsx): pelos bytes, esses vão ao extrator de Office da
    casa (`sei.office_texto`)."""
    corpo = arq.read_bytes()
    if corpo[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0") or corpo.startswith(b"{\\rtf"):
        from compliance_agent.sei.office_texto import com_senha, texto_de_office
        if com_senha(corpo):
            raise ForaDeAlcance(f"{arq.name}: arquivo do Office com senha; só abre com a senha de quem o emitiu")
        t = texto_de_office(corpo, maximo=MAX_OFFICE)
        if not t.strip():        # nunca «página em branco»: foi assim que mais de 200 pacotes sumiram sem alarme
            raise ErroPermanente(f"{arq.name}: arquivo do Office de {len(corpo)} bytes sem texto legível"
                                 + (f" — {SO_NA_VM1}" if _so_office(arq) and not shutil.which("soffice") else ""))
        return [{"pagina": 1, "perfil": perfil_pagina(t, 0.0, 0), "chars": len(t.strip()), "imagem": 0.0, "tracos": 0,
                 "texto": t}]
    import lxml.html
    raiz = lxml.html.fromstring(corpo)
    for el in raiz.xpath("//script|//style"):
        el.drop_tree()
    for el in raiz.xpath("//br|//p|//div|//tr|//li|//h1|//h2|//h3|//h4|//table"):
        el.tail = "\n" + (el.tail or "")
    t = "\n".join(ln.strip() for ln in raiz.text_content().splitlines() if ln.strip()) + "\n"
    return [{"pagina": 1, "perfil": perfil_pagina(t, 0.0, 0), "chars": len(t.strip()), "imagem": 0.0, "tracos": 0,
             "texto": t}]


def _eh_ole(arq: Path) -> bool:
    """.doc/.xls antigo: o PyMuPDF não o lê e o dava por nativo sem texto (23/12/2026: 16 peças)."""
    with open(arq, "rb") as f:
        return f.read(4) == b"\xd0\xcf\x11\xe0"


def _so_office(arq: Path) -> bool:
    """.doc/.xls antigo ou RTF: quem lê é o extrator de Office, não o PyMuPDF."""
    with open(arq, "rb") as f:
        return f.read(5) == b"{\\rtf" or _eh_ole(arq)


def _cortado(arq: Path) -> bool:
    """PDF sem o marcador de fim: a transferência parou no meio."""
    with open(arq, "rb") as f:
        cabeca = f.read(5)
        f.seek(max(0, arq.stat().st_size - 4096))
        return cabeca == b"%PDF-" and b"%%EOF" not in f.read()


def _eh_imagem(arq: Path) -> bool:
    """Foto com nome de .html: o leitor de HTML a devolvia como 200 mil letras sem sentido (23/12/2026)."""
    with open(arq, "rb") as f:
        c = f.read(12)
    return c.startswith((b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"II*\0", b"MM\0*")) or (c[:4] == b"RIFF" and c[8:] == b"WEBP")


def _eh_pdf(arq: Path) -> bool:
    with arq.open("rb") as f:
        return b"%PDF-" in f.read(1024)


def _juntado(arq: Path) -> bool:
    """Arquivo que alguém juntou (PDF, ZIP, Office, foto, vídeo), e não página que o SEI desenha: tela de menu ou de erro só
    chega como página. 30/12/2026, 180001/002393/2026: um ZIP de 20 MB, 260 folhas lidas, descartado como «tela do SEI»."""
    from compliance_agent.sei import pacote as PC
    with open(arq, "rb") as f:
        zipado = f.read(2) == b"PK"
    return zipado or _eh_pdf(arq) or _so_office(arq) or _eh_imagem(arq) or PC.precisa_derivar(arq)


def _desafio(arq: Path) -> bool:
    """O arquivo guardado é a página do firewall do SEI? «Inválida»: a árvore volta a pedir a peça certa."""
    from compliance_agent.sei.pesquisa_publica import eh_desafio
    return arq.stat().st_size <= 20_000 and eh_desafio(arq.read_bytes())


def _texto_poppler(arq: Path, folha: int) -> str:
    """O texto de UMA folha pelo poppler (`pdftotext`, nos 4 nós); "" se ele também não lê."""
    try:
        r = subprocess.run(["pdftotext", "-f", str(folha), "-l", str(folha), str(arq), "-"], capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace").rstrip("\f") if r.returncode == 0 else ""


def _folha_lida(pg, n: int) -> dict:
    t = pg.get_text("text") or ""
    fr = _fracao_imagem(pg)
    # traços só onde decidem (pouco texto e sem imagem grande): get_drawings custa em página pesada
    tr = contar_tracos(pg) if len(ocr_docs.texto_proprio(t)) < MIN_CHARS and fr < FRACAO_IMAGEM else 0
    if embaralhado(t):              # o texto não vale: a página vai ao OCR como se fosse foto
        return {"pagina": n, "perfil": ESCANEADA, "chars": 0, "imagem": round(fr, 4), "tracos": tr, "texto": "",
                "embaralhado": len(t)}
    t = _RX_CONTROLE.sub(" ", t)
    perfil = perfil_pagina(t, fr, tr)
    if perfil != ESCANEADA and not ocr_docs.texto_proprio(t) and tem_tinta(pg):
        perfil = perfil_pagina(t, fr, tr, tinta=True)
    return {"pagina": n, "perfil": perfil, "chars": len(t.strip()), "imagem": round(fr, 4), "tracos": tr, "texto": t}


def extrair(pdf: Path) -> dict:
    """Texto nativo e perfil de CADA página (1-based). PDF que não abre ⇒ ErroPermanente (o binário é o que é)."""
    import pymupdf as fitz
    from compliance_agent.sei import pacote as PC
    aberto = PC.documento(pdf)              # pacote ZIP: o PDF derivado, com todas as peças; senão, o próprio arquivo
    cortado = ""
    if aberto == pdf and (_so_office(pdf) or (pdf.suffix.lower() in (".html", ".htm") and pdf.stat().st_size > HTML_GRANDE_BYTES
                                             and not _eh_imagem(pdf))):
        paginas = _paginas_html(pdf)
    else:
        paginas = []
        try:
            doc = fitz.open(aberto)
            if not doc.needs_pass:
                PC.folhas(doc)
        except (RuntimeError, ValueError, IndexError, fitz.mupdf.FzErrorBase) as e:
            vazio = pdf.read_bytes()[:4] == b"PK\x05\x06"     # .zip sem nada dentro no lugar do anexo (01/01/2027)
            if not vazio and not _cortado(pdf):
                raise ErroPermanente(f"{pdf.name}: não abre como documento ({type(e).__name__}: {str(e)[:120]})") from e
            # versão inválida ⇒ a árvore pede a peça de novo ao SEI, em vez de o trabalho morrer na quarentena
            cortado = ("ZIP sem nada dentro" if vazio else "PDF cortado na transferência (sem o marcador de fim)") + ": pedir a peça de novo"
            doc = fitz.open()
            paginas = [{"pagina": 1, "perfil": BRANCA, "chars": 0, "imagem": 0.0, "tracos": 0, "texto": ""}]
        with doc:
            if doc.needs_pass:        # tentar 5 vezes não abre: 7 contas da Light e da Claro (25/12/2026)
                raise ForaDeAlcance(f"{pdf.name}: PDF com senha; só abre com a senha de quem o emitiu")
            for i in range(doc.page_count):
                try:
                    paginas.append(_folha_lida(doc.load_page(i), i + 1))
                except (RuntimeError, fitz.mupdf.FzErrorBase) as e:
                    # 01/01/2027: 4 folhas de 55 com recortes demais para o MuPDF derrubavam o documento inteiro
                    t = _RX_CONTROLE.sub(" ", _texto_poppler(aberto, i + 1)) if doc.is_pdf else ""
                    if not t.strip() or embaralhado(t):
                        raise ErroPermanente(f"{pdf.name}: folha {i + 1} não abre ({type(e).__name__}: {str(e)[:120]})") from e
                    paginas.append({"pagina": i + 1, "perfil": NATIVA, "chars": len(t.strip()), "imagem": 0.0, "tracos": 0,
                                    "texto": t})
    composto = QUEBRA.join(p["texto"] for p in paginas)
    motivo = cortado or invalido(composto, _juntado(pdf)) or ("página do firewall do SEI no lugar do documento" if _desafio(pdf) else "")
    return {**({} if aberto == pdf else {"revisao_anterior": True} if PC.REVISAO in aberto.name else {"pacote": PC.VERSAO}),
            "paginas": paginas, "perfil": perfil_documento(paginas, motivo), "invalido": motivo,
            "texto_sha": sha256_texto(composto), "chars": len(composto.strip()),
            "escaneadas": [p["pagina"] for p in paginas if p["perfil"] == ESCANEADA]}


def texto_composto(lateral: dict) -> str:
    return QUEBRA.join(p.get("texto") or "" for p in lateral.get("paginas") or [])


def versao_motor() -> str:
    import pymupdf as fitz
    return f"PyMuPDF {fitz.VersionBind}"


# ══ 4. onde está o binário ══════════════════════════════════════════════════════════════════════════════════════
# 15/12/2026: captura que fica só no nó que capturou (interruptor `e3_espelhar` = 0). Nó → (host ssh, cache, rsync de lá).
# O it-campo é Windows: o ssh cai no PowerShell e o rsync roda no WSL (`wsl -e rsync`); VM-1, VM-2 e VM-3 têm a chave.
ORIGENS_DA_CAPTURA = {"itcampo": ("it-campo", "/home/iterj/JFN-worker/data/sei_cache", "wsl -e rsync"),
                      "vm3": ("vm3-ts", "/home/ubuntu/JFN-worker/data/sei_cache", "")}
_FALHAS_RSYNC: list[str] = []      # 16/12/2026: o erro final dizia só «não está no disco» e escondia o rsync que falhou


def _anotar(host: str, r) -> None:
    from compliance_agent import no_fora as NF
    NF.anotar_rsync(host, r)
    if r.returncode != 0:
        _FALHAS_RSYNC.append(f"{host} rc={r.returncode} {(getattr(r, 'stderr', '') or '').strip()[-160:]}")


# 23/12/2026: o arquivo trazido pela POSIÇÃO (`064.pdf`) caía na pasta da captura deste nó, em cima do 064 daqui, que é
# outro documento. O que vem de fora mora em pasta própria; a da captura só a captura escreve.
DE_OUTRO_NO = "__de_"


# 29/12/2026: cada texto abria duas conexões para trazer UM arquivo, com o documento seguinte do mesmo processo logo atrás
# (45% do tempo do E4 no it-campo; na VM-3 os 4 leitores ficavam só nisso). Os próximos da árvore vêm na mesma viagem.
VIZINHOS_DA_VIAGEM = 30
VIZINHO_LEVE = "3m"                # maior que isto só vem quando alguém pedir


def _proximos(outdir: Path, doc_id_arquivos: list[str]) -> list[str]:
    """Os arquivos que vêm depois do pedido na ordem da árvore e ainda não estão aqui."""
    man = json.loads((outdir / "manifest.json").read_text(encoding="utf-8"))
    nomes = [str(e.get("arquivo") or "") for e in man.get("docs") or [] if isinstance(e, dict)]
    ini = max((i for i, n in enumerate(nomes) if n in doc_id_arquivos), default=len(nomes)) + 1
    faltam = [n for n in nomes[ini:] if n and n not in doc_id_arquivos and not (outdir / n).is_file()]
    return faltam[:VIZINHOS_DA_VIAGEM]


def _rsync_de(host: str, base: str, outdir: Path, rsync_remoto: str | None = None,
              so_do: tuple[str, str] | None = None, vizinhos: bool = False) -> bool:
    """`so_do` = (processo, doc_id): traz o manifesto e só os arquivos desse documento. 16/12/2026: a pasta inteira
    (integra_330018_000547_2022: 955 arquivos, 1,4 GB, com --checksum dos dois lados) estourava os 900 s e o texto de
    UM documento ficava em laço de TimeoutExpired."""
    import tempfile
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = ["rsync", "-a", "--checksum", "--timeout=120"] + ([f"--rsync-path={rsync_remoto}"] if rsync_remoto else [])
    origem = f"{host}:{base.rstrip('/')}/{outdir.name.partition(DE_OUTRO_NO)[0]}/"
    if so_do is None:
        r = subprocess.run(cmd + [origem, f"{outdir}/"], capture_output=True, text=True, timeout=900)
        _anotar(host, r)
        return r.returncode == 0 and (outdir / "manifest.json").is_file()
    r = subprocess.run(cmd + [origem + "manifest.json", f"{outdir}/"], capture_output=True, text=True, timeout=300)
    _anotar(host, r)
    if r.returncode != 0 or not (outdir / "manifest.json").is_file():
        return False
    try:
        nomes = sorted({str(p.relative_to(outdir)) for p in _do_manifesto(outdir, *so_do)})
    except (RuntimeError, ValueError):
        return False
    if not nomes:                                 # o manifesto não dá arquivo para o documento: o chamador decide
        return True

    def trazer(lista: list[str], *extra: str):
        with tempfile.NamedTemporaryFile("w", suffix=".lista", encoding="utf-8") as f:
            f.write("\n".join(lista) + "\n")
            f.flush()
            return subprocess.run(cmd + [*extra, f"--files-from={f.name}", origem, f"{outdir}/"], capture_output=True,
                                  text=True, timeout=900)
    if vizinhos and (juntos := _proximos(outdir, nomes)):
        r = trazer(nomes + juntos, f"--max-size={VIZINHO_LEVE}")
        if r.returncode in (0, 23) and all((outdir / n).is_file() for n in nomes):      # 23: um vizinho já não está lá
            return True
    r = trazer(nomes)
    _anotar(host, r)
    return r.returncode == 0


def trazer_captura(outdir: Path, origem: str | None = None, so_do: tuple[str, str] | None = None,
                   vizinhos: bool = False) -> bool:
    """A pasta da captura não está neste nó: traz do NÓ QUE CAPTUROU (`origem` = `aquisicao.no`, quando ele guarda a
    captura sem espelho) e, se não der, da cópia canônica na VM-2 (JFN_E3_ESPELHO, a mesma do E3) — 26/11/2026: o E4
    tem a VM-1 de volta e o E5 prefere o it-campo, mas a captura morava só na VM-2 (§3.5). Nenhuma fonte serviu ⇒ False
    (o chamador segue com o erro de antes). O sha256 da versão é conferido depois, venha de onde vier."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    if origem and origem != BO.no_atual() and origem in ORIGENS_DA_CAPTURA and not BO.no_fora(origem):
        host, base, rs = ORIGENS_DA_CAPTURA[origem]
        if _rsync_de(host, base, outdir, rs, so_do, vizinhos):
            return True
    destino = os.environ.get("JFN_E3_ESPELHO")
    if not destino:
        return False
    host, _, base = destino.partition(":")
    if host == BO.SSH_DO_NO.get(BO.no_atual()):
        # 29/12/2026: a VM-2 pedia a ela mesma pela rede, o nome não resolvia e a triagem lia «rede» em vez de «sumiu, recapturar»
        return False
    return _rsync_de(host, base, outdir, so_do=so_do, vizinhos=vizinhos)


def _do_manifesto(outdir: Path, processo: str, doc_id: str) -> list[Path]:
    """Os arquivos que o manifesto da captura dá para este documento. Manifesto ilegível = nenhum: quem decide é a versão
    achada pelo sha256 (nuvem, índice). 23/12/2026: um de 0 byte (disco cheio em 18/12) prendia 15 PDFs que o índice tinha."""
    try:
        man = json.loads((outdir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.warning("%s: manifesto da captura ilegível em %s (%s)", processo, outdir, e)
        return []
    ent = [e for e in (man.get("docs") or []) if isinstance(e, dict)]
    ids = DI.ids_documentos([{"titulo": e.get("titulo", ""), "i": e.get("i")} for e in ent])
    return [outdir / str(e.get("arquivo") or "") for k, e in zip(ids, ent) if k == doc_id]


def _da_retomada(outdir: Path, no: str | None, id_documento: str | None, sha: str) -> Path | None:
    """O PDF que a recaptura tirou do lugar porque a árvore ganhou documento: `_retomada/<id>.pdf`, aqui ou no nó que
    capturou. 23/12/2026: 79 documentos de 150016/014445/2024 «não estavam no disco» e estavam todos ali."""
    if not id_documento:
        return None
    p = outdir / "_retomada" / f"{id_documento}.pdf"
    if not p.is_file():
        from compliance_agent.aplicacao.estagios import binario_onde as BO
        host, base, rs = ORIGENS_DA_CAPTURA.get(no or "", ("", "", ""))
        if not host:
            host, _, base = (os.environ.get("JFN_E3_ESPELHO") or "").partition(":")
        if not host or no == BO.no_atual() or BO.no_fora(no):
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["rsync", "-a", "--timeout=120", *([f"--rsync-path={rs}"] if rs else []),
                            f"{host}:{base.rstrip('/')}/{outdir.name}/_retomada/{p.name}", str(p)],
                           capture_output=True, text=True, timeout=300)
        _anotar(host, r)
    return p if p.is_file() and sha256_arquivo(p) == sha else None


def localizar_binario(con, processo: str, doc_id: str, sha: str, arquivo: str | None = None,
                      tipos: tuple[str, ...] = ("texto", "arquivar")) -> Path:
    """O PDF da versão: o `arquivo` do payload ou, sem ele, o do manifesto da aquisição do E3 que gravou a versão.
    Em qualquer caso o sha256 recalculado TEM de ser o da versão (senão é outro arquivo no lugar). `tipos`: os jobs de quem
    chama, que esperam juntos quando o binário só está em nó fora do ar."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    # 23/12/2026: 65% do tempo do E4 no it-campo era procurar pela rede, documento a documento, um PDF que já estava aqui
    if not arquivo and (local := BO.neste_no(con, sha, A.RAIZ)) is not None:
        return local
    candidatos: list[Path] = []
    captura, pedidos = None, []
    if arquivo:
        p = Path(arquivo)
        candidatos.append(p if p.is_absolute() else A.RAIZ / p)
    else:
        r = con.execute("SELECT a.detalhe->>'outdir', a.no, v.id_documento FROM versoes v JOIN aquisicao a ON a.id = v.aquisicao_id "
                        "WHERE v.processo = %s AND v.doc_id = %s AND v.sha256 = %s AND v.hash_de = 'binario'",
                        (processo, doc_id, sha)).fetchone()
        if r is None or not r[0]:
            raise ErroPermanente(f"{processo} {doc_id}: versão binária {sha[:12]} sem aquisição no PG")
        outdir = Path(r[0]) if Path(r[0]).is_absolute() else A.RAIZ / r[0]
        captura = (outdir, r[1], r[2])
        candidatos = _do_manifesto(outdir, processo, doc_id) if (outdir / "manifest.json").is_file() else []
        fora = outdir.with_name(f"{outdir.name}{DE_OUTRO_NO}{r[1] or 'espelho'}")
        # 27/11/2026: um manifesto ANTIGO neste nó (captura anterior, PDFs já no frio) não é a captura que gravou
        # esta versão — 46 jobs do E4 em quarentena por isso. Regra: o que decide é a VERSÃO estar no disco, não o
        # manifesto existir; não achou (ou achou outro sha) ⇒ traz a cópia canônica UMA vez e procura de novo.
        def aqui(ps: list[Path]) -> bool:
            return any(p.is_file() and sha256_arquivo(p) == sha for p in ps)
        # 29/12/2026: com o manifesto já aqui e o PDF já guardado, cada documento ainda fazia uma viagem de rede ao nó que
        # capturou, sempre sem achar nada (17% do tempo do E4). Primeiro o pacote conhecido; o sha256 decide, como sempre.
        # 01/01/2027: vale também para a captura feita AQUI e já guardada (era 23% do tempo no it-campo, sempre sem achar nada).
        if not aqui(candidatos):
            # o registro do arquivamento conhece o PDF pelo sha256: antes do nome, que muda entre capturas, e da rede
            if (guardado := BO.do_arquivo(con, sha)) is not None:
                return guardado
            conhecidos = _do_manifesto(fora, processo, doc_id) if (fora / "manifest.json").is_file() else []
            # e os caminhos que o índice por sha guardou, de qualquer máquina (eram a última pergunta: 4,5 s de rede antes dela)
            do_indice = [Path(cam) for _, cam in BO.copias(con, sha)]
            pedidos = list(dict.fromkeys([*do_indice, *candidatos, *conhecidos])) if not aqui(conhecidos) else []
            for p in pedidos:
                if (nuvem := BO.da_nuvem(p, sha)) is not None:
                    BO.registrar(con, sha, BO.no_atual(), nuvem.resolve(), "nuvem", nuvem.stat().st_size)
                    return nuvem
        if not aqui(candidatos):
            from compliance_agent.armazenamento import _um_por_pacote
            with _um_por_pacote(str(fora)):         # um traz por processo; os outros esperam e já acham o deles
                de_fora = _do_manifesto(fora, processo, doc_id) if (fora / "manifest.json").is_file() else []
                if not aqui(de_fora):
                    # o OCR pede documento avulso (o escaneado); o texto e o arquivo leem o processo inteiro, em ordem
                    de_fora = (_do_manifesto(fora, processo, doc_id)
                               if trazer_captura(fora, r[1], (processo, doc_id), "texto" in tipos) else [])
            candidatos += de_fora
    # 21/12/2026: a árvore ganhou documento, a numeração andou (144.pdf → 149.pdf) e o arquivo do nome passou a ser OUTRO
    # documento. Desistir aqui prendeu 505 jobs cujo binário o índice por sha conhecia (505 de 505). O nome errado só
    # encerra se nem a nuvem nem o índice tiverem o sha.
    trocado = None
    for p in candidatos:
        if p.is_file():
            if sha256_arquivo(p) != sha:
                trocado = p
                continue
            BO.registrar(con, sha, BO.no_atual(), p.resolve(), "localizador", p.stat().st_size)
            return p
    # 29/11/2026 (dono: «tem que ter índice nisso tudo»; «devem estar nas nuvens»): não está aqui ⇒ 1º a porta única de
    # armazenamento pelo caminho do manifesto (arquivado a partir daqui), 2º o índice de onde está cada binário
    for p in (c for c in candidatos if c not in pedidos):
        nuvem = BO.da_nuvem(p, sha)
        if nuvem is not None:
            BO.registrar(con, sha, BO.no_atual(), nuvem.resolve(), "nuvem", nuvem.stat().st_size)
            return nuvem
    achado = (BO.buscar(con, sha, A.RAIZ) or BO.do_arquivo(con, sha)
              or (_da_retomada(*captura, sha) if captura else None))
    # 25/12/2026: com o it-campo desligado, o documento que só ele tem gastava as tentativas, ia à quarentena e a procura nos
    # pacotes (feita sem o HD2) ficava valendo como completa por 12 h
    if achado is None and (fora := BO.nos_fora_com_copia(con, sha, captura[1] if captura else None)):
        BO.esperar_no(fora, tipos, f"{processo} {doc_id}: binário {sha[:12]} espera {', '.join(fora)} voltar (fora do ar)")
    achado = achado or BO.do_processo(con, processo, sha)
    if achado is not None:
        return achado
    if con is not None and (guardado := BO.guardado_fora_de_alcance(con, sha)) is not None:
        raise Adiado(f"{processo} {doc_id}: binário {sha[:12]} guardado em {guardado}, não veio agora — tento de novo",
                     datetime.now(timezone.utc) + timedelta(hours=1))
    if trocado is not None:
        raise ErroPermanente(f"{processo} {doc_id}: {trocado.name} não é a versão {sha[:12]} (sha256 diferente)")
    raise RuntimeError(f"{processo} {doc_id}: binário {sha[:12]} não está no disco (procurei {len(candidatos)}) "
                       "nem no índice de onde está cada binário (binario_onde)"
                       + (f"; rsync falhou: {' | '.join(_FALHAS_RSYNC[-2:])}" if _FALHAS_RSYNC else ""))


# ══ 5. registro no PG ═══════════════════════════════════════════════════════════════════════════════════════════
_INS_TR = ("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, parametros) "
           "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT ON CONSTRAINT transformacao_unica DO NOTHING")
# o E4 grava a versão do ESTÁGIO na chave (texto_ocr_002): reprocessar com lógica nova grava linha nova (histórico)
_INS_TR_VERSAO = ("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, "
                  "parametros, versao_estagio) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                  # 23/12/2026: mesmo texto refeito em outra máquina regrava o lateral (ele guarda o caminho do PDF), e o
                  # `lateral_sha` antigo ficava no PG: 111 textos de 31 processos reprovados para sempre
                  "ON CONFLICT ON CONSTRAINT transformacao_unica DO UPDATE SET id = excluded.id, parametros = excluded.parametros")
_INS_VER = ("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, ocr, vista_em, hash_de) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,'texto') ON CONFLICT DO NOTHING")


def transformacao_de(con, processo: str, doc_id: str, tipo: str, entrada_sha: str,
                     versao_estagio: str | None = None) -> dict | None:
    """A transformação mais recente desta entrada; com `versao_estagio`, só a gravada por ESSA versão do estágio (a
    conferência do efeito compara com a linha da mesma versão)."""
    sql = ("SELECT saida_sha, motor, versao_motor, parametros FROM transformacao WHERE processo = %s AND "
           "doc_id = %s AND tipo = %s AND entrada_sha = %s")
    par: list = [processo, doc_id, tipo, entrada_sha]
    if versao_estagio is not None:
        sql += " AND versao_estagio = %s"
        par.append(versao_estagio)
    r = con.execute(sql + " ORDER BY id DESC LIMIT 1", par).fetchone()
    return None if r is None else {"saida_sha": r[0], "motor": r[1], "versao_motor": r[2], "parametros": r[3]}


_CHAVES_EX = ("paginas", "perfil", "invalido", "texto_sha", "chars", "escaneadas")


def extracao_feita(con, sha: str) -> dict | None:
    """A extração JÁ FEITA destes bytes (mesmo sha256 binário) pelo MESMO motor@versão e lógica do E4, em qualquer
    documento — o lateral dela conferido pelo sha gravado. O8.5 (leitura única): o ensaio de 25/11 mediu o MESMO PDF
    anexado duas vezes no processo 330002/028372/2026 (sei:142288890 e sei:142290226) aberto e extraído por dois jobs.
    Extrair é determinístico sobre os bytes: a 2ª vez reusa o resultado. Sem extração anterior conferível, None."""
    for rel, lat_sha in con.execute(
            "SELECT parametros->>'lateral', parametros->>'lateral_sha' FROM transformacao WHERE tipo = %s AND "
            "entrada_sha = %s AND motor = %s AND versao_motor = %s AND parametros->>'versao' = %s ORDER BY id",
            (TIPO_TRANSFORMACAO, sha, MOTOR, versao_motor(), VERSAO)):
        if not rel:
            continue
        lat = ler_lateral(lateral_local(rel))
        if lat is not None and lat[1] == lat_sha and lat[0].get("entrada_sha") == sha \
                and all(k in lat[0] for k in _CHAVES_EX):
            return {k: lat[0][k] for k in (*_CHAVES_EX, "pacote") if k in lat[0]}
    return None


def registrar(con, processo: str, doc_id: str, sha: str, ex: dict, lateral: Path, lateral_sha: str,
              ctx: Contexto) -> dict:
    vm = versao_motor()
    try:
        rel = str(lateral.resolve().relative_to(A.RAIZ))
    except ValueError:
        rel = str(lateral)
    params = {"perfil": ex["perfil"], "paginas": [[p["pagina"], p["perfil"], p["chars"]] for p in ex["paginas"]],
              "lateral": rel, "lateral_sha": lateral_sha, "min_chars": MIN_CHARS, "fracao_imagem": FRACAO_IMAGEM,
              "min_tracos": MIN_TRACOS_VETOR,
              "invalido": ex["invalido"] or None, "versao": VERSAO, "job": ctx.chave, "ficha": ctx.ficha,
              "regra_invalido": REGRA_INVALIDO}
    com_texto = ex["chars"] > 0 and ex["perfil"] != INVALIDA
    with con.transaction():
        con.execute(_INS_TR_VERSAO, (processo, doc_id, TIPO_TRANSFORMACAO, sha, ex["texto_sha"], MOTOR, vm,
                                     json.dumps(params, ensure_ascii=False), VERSAO))
        if com_texto:
            con.execute(_INS_VER, (processo, doc_id, ex["texto_sha"], ex["chars"], ORIGEM, None,
                                   time.strftime("%Y-%m-%d %H:%M:%S")))
    return {"processo": processo, "doc_id": doc_id, "entrada_sha": sha, "texto_sha": ex["texto_sha"],
            "perfil": ex["perfil"], "escaneadas": ex["escaneadas"], "chars": ex["chars"],
            "paginas": len(ex["paginas"]), "lateral": str(lateral), "versao_texto": com_texto,
            "invalido": ex["invalido"] or None, "motor": f"{MOTOR}@{vm}", "versao": VERSAO}


# ══ 6. contrato do estágio ══════════════════════════════════════════════════════════════════════════════════════
def alvo_do(payload: dict, ctx: Contexto) -> tuple[str, str, str]:
    """(processo, doc_id, sha256 binário) do payload; a chave `tipo:<processo>|<doc_id>|<sha16>` só completa. Item da
    fila LEGADA (`payload.rel`, migrado por `texto_ocr_legado`) pode vir sem sha256: '' — o handler o calcula do
    arquivo achado (a versão é o arquivo que existe; não há binário do E3 para comparar)."""
    partes = (ctx.chave.split(":", 1)[1] if ":" in ctx.chave else "").split("|")
    processo = A.processo_do({"processo": payload.get("processo") or partes[0]}, ctx)
    doc_id = str(payload.get("doc_id") or (partes[1] if len(partes) > 1 else "")).strip()
    sha = str(payload.get("sha256") or "").strip().lower()
    if payload.get("rel") and not sha:
        if not doc_id:
            raise ErroPermanente("item legado sem doc_id")
        return processo, doc_id, ""
    if not doc_id or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ErroPermanente(f"payload sem doc_id/sha256 válidos: {doc_id!r} {sha[:16]!r}")
    return processo, doc_id, sha


def chave_job(tipo: str, processo: str, doc_id: str, sha: str) -> str:
    return f"{tipo}:{processo}|{doc_id}|{sha[:16]}"


def eventos_de(ef: dict) -> list[dict]:
    k = f"{ef['processo']}|{ef['doc_id']}"
    det = {"sha256": ef["entrada_sha"], "texto_sha": ef["texto_sha"]}
    if ef["perfil"] == INVALIDA:
        return [{"fonte": "texto", "tipo": "invalido", "chave": k, "detalhe": {**det, "motivo": ef["invalido"]}}]
    ev = []
    if ef["versao_texto"]:
        ev.append({"fonte": "texto", "tipo": "texto_novo", "chave": k, "detalhe": det})               # → E8
    if ef["escaneadas"]:
        ev.append({"fonte": "texto", "tipo": "pagina_escaneada", "chave": k,                          # → E5
                   "detalhe": {**det, "paginas": ef["escaneadas"]}})
    else:
        ev.append({"fonte": "texto", "tipo": "sem_ocr", "chave": k, "detalhe": det})                  # → E7
    return ev


def _handler(payload: dict, ctx: Contexto) -> Resultado:
    from compliance_agent.forense.origem_arquivos import origem
    from compliance_agent.sei import fala as FL
    from compliance_agent.sei import pacote as PC
    processo, doc_id, sha = alvo_do(payload, ctx)
    con = conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        pdf = localizar_binario(con, processo, doc_id, sha, payload.get("arquivo"))
        ex = extracao_feita(con, sha)                        # O8.5: os mesmos bytes não são lidos duas vezes
        if ex is None or ex["invalido"] or cortado_no_teto_antigo(ex) or (            # descartado pela regra antiga, ou lido «em branco» até 23/12: refaz
                any(a_reler(p["texto"]) or _RX_CONTROLE.search(p["texto"] or "") for p in ex["paginas"])) or (
                ex.get("pacote") and FL.disponivel() and any(FL.PENDENTE in p["texto"] for p in ex["paginas"])) or (
                not ex.get("pacote") and (_eh_ole(pdf) or PC.precisa_derivar(pdf) or _desafio(pdf))):
            ex = extrair(pdf)
        lat = caminho_lateral(processo, doc_id, sha, "e4", Path(payload["raiz_texto"]) if payload.get("raiz_texto")
                              else None)
        lat_sha = gravar_lateral(lat, {"versao": VERSAO, "processo": processo, "doc_id": doc_id, "entrada_sha": sha,
                                       "arquivo": str(pdf), "origem": origem(pdf), **ex})
        gravar_planilha(pdf, ex, lat)
        ef = registrar(con, processo, doc_id, sha, ex, lat, lat_sha, ctx)
    finally:
        con.close()
    ef["arquivo"] = str(pdf)
    if ex.get("pacote") and any(FL.PENDENTE in p["texto"] for p in ex["paginas"]):
        ef["fala_pendente"] = True          # a rotina `fala_pendente` manda ao nó que tem o transcritor
    return Resultado(efeito=ef, eventos=eventos_de(ef))


def conferir(con, ef: dict) -> dict:
    t = transformacao_de(con, ef["processo"], ef["doc_id"], TIPO_TRANSFORMACAO, ef["entrada_sha"],
                         ef.get("versao") or VERSAO)
    if t is None:
        return {"ok": False, "motivo": "transformacao texto_nativo desta versão do estágio não está no PG"}
    lat = ler_lateral(lateral_local(ef["lateral"]))
    c = {"lateral_existe": lat is not None,
         "lateral_sha": lat is not None and lat[1] == (t["parametros"] or {}).get("lateral_sha"),
         "saida_sha": t["saida_sha"] == ef["texto_sha"]}
    pdf = Path(ef.get("arquivo") or "")
    if pdf.is_file():
        c["binario_sha"] = sha256_arquivo(pdf) == ef["entrada_sha"]
        re_ex = extrair(pdf)
        c["perfil_relido"] = [p["perfil"] for p in re_ex["paginas"]] == [p[1] for p in t["parametros"]["paginas"]]
        c["texto_relido"] = re_ex["texto_sha"] == t["saida_sha"]
    else:
        c["binario_sha"] = c["perfil_relido"] = c["texto_relido"] = False
    if lat is not None:
        c["texto_do_lateral"] = sha256_texto(texto_composto(lat[0])) == t["saida_sha"]
    # 26/12/2026: a página em branco conferida pelo OCR (`sei:e5`) já tem a versão vazia; só a gravada por ESTE estágio contradiz
    dono = con.execute("SELECT origem FROM versoes WHERE processo = %s AND doc_id = %s AND sha256 = %s AND "
                       "hash_de = 'texto'", (ef["processo"], ef["doc_id"], ef["texto_sha"])).fetchone()
    c["versao_texto"] = dono is not None if ef["versao_texto"] else dono is None or dono[0] != ORIGEM
    c["ok"] = all(c.values())
    return c


def _efeito(payload: dict, ctx: Contexto, resultado: Resultado) -> bool:
    con = conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        c = conferir(con, resultado.efeito)
    finally:
        con.close()
    resultado.efeito["conferencia"] = c
    return bool(c["ok"])


ESTAGIO = Estagio(handler=_handler, efeito=_efeito, recursos=["cpu_leve"], prioridade=60,
                  volta={"nos": ["vm1"], "nota": "CPU leve: VM-2 e VM-1"})


# 26/12/2026: título da peça que prova a despesa. Com 680 mil textos por ordem de chegada, contrato e atesto esperavam atrás de
# 157 mil despachos de encaminhamento. A expansão marca `prova` no payload; quem sobe a prioridade é uma regra só
# (tools/priorizar_urgentes.adiantar_provas, na VM-1), porque só lá se sabe se o processo tem OB paga.
_RX_PROVA = re.compile(
    r"^\W*(?:(?:anexo|sei|c[óo]pia|extrato)\b(?:\s+d[eoa]\b)?|primeiro|segundo|terceiro|quarto|quinto)?[\W\dªº]*(?:"
    r"(?:termo\s+(?:de\s+)?)?(?:aditivo|aditamento)\b|contrato\b(?!\s+social)|atest(?:o|e|ado|a[çc][ãa]o)\b|"
    r"(?:(?:boletim|planilha|folha|relat[óo]rio|mem[óo]ria|laudo)\s+(?:de\s+)?)?[\W\dªº]*medi[çc][ãa]o\b|"
    r"notas?\s+fisca(?:l|is)\b|nfs?-?e?\b|danfe\b|notas?\s+de\s+(?:empenho|liquida[çc][ãa]o)\b|ordem\s+banc[áa]ria\b|ob\b|"
    r"parecer\b|termo\s+de\s+refer[êe]ncia\b|relat[óo]rio\s+(?:de\s+)?fiscaliza)", re.I)
_RX_PROVA_FORA = re.compile(r"capacidade|regularidade|minuta|disponibilidade|cancelamento|\bsaldo\b", re.I)


def peca_de_prova(titulo) -> bool:
    """Contrato, aditivo, atesto, medição, nota fiscal, empenho, liquidação, OB, parecer, termo de referência ou fiscalização."""
    t = str(titulo or "")
    return bool(_RX_PROVA.search(t)) and not _RX_PROVA_FORA.search(t)


# 26/12/2026: dos 3.031 textos que três processos passados à frente puseram em prioridade 1, cerca de 1.241 eram destes. Título
# vago («Anexo», «Planilha», «Ordem de Serviço») NÃO entra: ali estavam OB, medição e folha de ponto.
_RX_BUROCRATICA = re.compile(
    r"^\W*(?:anexo\b[\W\d]*)?(?:despachos?\s+(?:de\s+)?encaminhamento|e-?mails?\b|correio\s+eletr[ôo]nico|certid(?:[ãa]o|[õo]es)\b|"
    r"certificado\s+de\s+regularidade|cndt\b|check\W?list\b|recibo\s+eletr[ôo]nico\s+de\s+protocolo|"
    r"termo\s+de\s+(?:encerramento|cancelamento|juntada))", re.I)
_RX_PROVA_NO_TITULO = re.compile(r"atest|medi[çc]|liquida|pagament|empenho|fatura|nota\s+fiscal|\bNF|\bOBs?\b|contrato|aditivo", re.I)


def peca_burocratica(titulo) -> bool:
    """Encaminhamento, e-mail, certidão, checklist e recibo do protocolo, se o título não fala de despesa. Não herda a prioridade 1."""
    t = str(titulo or "")
    return bool(_RX_BUROCRATICA.search(t)) and not _RX_PROVA_NO_TITULO.search(t)


# 31/12/2026: a peça que diz quem caiu no certame e por quê. `prova` olha a despesa, e só vale em processo com OB paga: 1.042
# licitações já capturadas esperavam o edital e a ata atrás de 600 mil textos. São 8% das peças delas.
_RX_CERTAME = re.compile(
    r"\bata\b(?!\s+de\s+registro)|julgamento|adjudica|homologa|habilita[çc]|classifica[çc][ãa]o(?!\s+de\s+despesa)|\brecurso\b|contrarraz|"
    r"edital|impugna|esclarecimento|mapa\s+(?:comparativo|de\s+(?:lances|pre[çc]os))|\bpropostas?\b|\blances?\b|preg[ãa]o|dilig[êe]ncia|vencedor", re.I)


def peca_de_certame(titulo) -> bool:
    """Edital, ata da sessão, proposta, lances, habilitação, julgamento, recurso, adjudicação ou homologação."""
    return bool(_RX_CERTAME.search(str(titulo or "")))


def marca_do_titulo(titulo) -> dict:
    return ({"prova": True} if peca_de_prova(titulo) else {"certame": True} if peca_de_certame(titulo) else
            {"burocratica": True} if peca_burocratica(titulo) else {})


def jobs_da_aquisicao(con, aquisicao_id: str) -> list[dict]:
    """O evento `capturar/versao_nova` (uma aquisição do E3) → um job `texto:` por versão binária dela, e pela última
    versão de cada documento do mesmo processo que ainda não tem texto. 22/12/2026: a captura que morria depois de gravar
    as versões e antes do evento deixava os documentos sem texto para sempre — a seguinte via «nada mudou» (32 mantidos),
    não ganhava versão nenhuma, a expansão dava 0 job com «feito», e a leitura (E8) esperava um texto que ninguém faria."""
    linhas = con.execute(
        "SELECT v.processo, v.doc_id, v.sha256, d.titulo FROM ("
        "SELECT processo, doc_id, sha256 FROM versoes WHERE aquisicao_id = %s AND hash_de = 'binario' UNION "
        "SELECT u.processo, u.doc_id, u.sha256 FROM (SELECT DISTINCT ON (doc_id) processo, doc_id, sha256 FROM versoes "
        "WHERE processo = (SELECT detalhe->>'processo' FROM aquisicao WHERE id = %s) AND hash_de = 'binario' "
        "ORDER BY doc_id, vista_em DESC, sha256) u WHERE NOT EXISTS (SELECT 1 FROM transformacao t WHERE "
        "t.processo = u.processo AND t.doc_id = u.doc_id AND t.entrada_sha = u.sha256 AND t.tipo IN ('texto_nativo', 'ocr'))) v "
        "LEFT JOIN documentos d ON d.processo = v.processo AND d.doc_id = v.doc_id ORDER BY 1, 2", (aquisicao_id, aquisicao_id)).fetchall()
    return [{"tipo": "texto", "chave": chave_job("texto", p, d, s), "payload": {
        "processo": p, "doc_id": d, "sha256": s, "estagio": "E4", **marca_do_titulo(t)}}
            for p, d, s, t in linhas]


_SEM_TEXTO = ("NOT EXISTS (SELECT 1 FROM transformacao t WHERE t.processo = u.processo AND t.doc_id = u.doc_id AND "
              "t.entrada_sha = u.sha256 AND t.tipo IN ('texto_nativo', 'ocr'))")


def deve_texto(con, processo: str) -> bool:
    """Algum documento capturado deste processo segue sem texto? A captura retomada depois de uma queda acha «nada mudou» e
    não avisava a leitura (23/12/2026: 135.209 documentos de 1.357 processos baixados e fora da fila de texto)."""
    if con.execute("SELECT to_regclass('transformacao')").fetchone()[0] is None:
        return False
    return con.execute(
        "SELECT EXISTS (SELECT 1 FROM (SELECT DISTINCT ON (doc_id) processo, doc_id, sha256 FROM versoes WHERE processo = %s "
        "AND hash_de = 'binario' ORDER BY doc_id, vista_em DESC, sha256) u WHERE " + _SEM_TEXTO + ")", (processo,)).fetchone()[0]


def orfaos(con, con_fluxo) -> list[tuple[str, str, int]]:
    """[(processo, última aquisição, documentos)] capturados, sem texto e sem NENHUM job que os vá ler. Fica de fora o
    processo cuja captura ou expansão ainda está aberta: ele mesmo avisará."""
    abertos = {r[0] for r in con_fluxo.execute("SELECT chave FROM jobs WHERE tipo = 'texto' AND estado IN ('fila', 'reservado', "
                                               "'quarentena', 'falhou_efeito')").fetchall()}
    a_caminho = {r[0] for r in con_fluxo.execute("SELECT payload->>'processo' FROM jobs WHERE tipo IN ('capturar', 'expandir:texto')"
                                                 " AND estado IN ('fila', 'reservado')").fetchall()}
    out: dict[str, list] = {}
    for p, d, s, aq in con.execute(
            "SELECT u.processo, u.doc_id, u.sha256, u.aquisicao_id FROM (SELECT DISTINCT ON (processo, doc_id) processo, doc_id, "
            "sha256, aquisicao_id, vista_em FROM versoes WHERE hash_de = 'binario' ORDER BY processo, doc_id, vista_em DESC, sha256) u "
            "WHERE " + _SEM_TEXTO + " ORDER BY u.processo, u.vista_em").fetchall():
        if p in a_caminho or aq is None or chave_job("texto", p, d, s) in abertos:
            continue
        x = out.setdefault(p, [aq, 0])
        x[0], x[1] = aq, x[1] + 1
    return [(p, aq, n) for p, (aq, n) in out.items()]


_VIGENTE = ("(SELECT v.sha256 FROM versoes v WHERE v.processo = {0}.processo AND v.doc_id = {0}.doc_id AND v.hash_de = 'binario' "
            "ORDER BY v.vista_em DESC, v.sha256 LIMIT 1) = {0}.entrada_sha")


def orfaos_ocr(con, con_fluxo) -> list[tuple[str, str, str, dict]]:
    """[(fonte, tipo, chave, detalhe)] dos avisos que faltaram no caminho do OCR, só da versão vigente: página escaneada sem
    OCR (E5) e OCR sem conferência (E6). Um único documento assim barra a perícia do processo inteiro."""
    abertos = {r[0] for r in con_fluxo.execute("SELECT chave FROM jobs WHERE tipo IN ('ocr', 'confirmar_ocr') AND estado IN "
                                               "('fila', 'reservado', 'quarentena', 'falhou_efeito')").fetchall()}
    sem_ocr = con.execute(
        "SELECT t.processo, t.doc_id, t.entrada_sha, t.saida_sha FROM transformacao t WHERE t.tipo = 'texto_nativo' AND "
        "t.parametros->>'perfil' IN ('escaneada', 'mista') AND EXISTS (SELECT 1 FROM jsonb_array_elements(t.parametros->'paginas') x "
        "WHERE jsonb_typeof(x) = 'array' AND x->>1 = 'escaneada') AND NOT EXISTS (SELECT 1 FROM transformacao o WHERE o.tipo = 'ocr' "
        "AND o.processo = t.processo AND o.doc_id = t.doc_id AND o.entrada_sha = t.entrada_sha) AND " + _VIGENTE.format("t")).fetchall()
    sem_conf = con.execute(
        "SELECT o.processo, o.doc_id, o.entrada_sha, o.saida_sha FROM transformacao o WHERE o.tipo = 'ocr' AND NOT EXISTS (SELECT 1 "
        "FROM ocr_conferencia c WHERE c.processo = o.processo AND c.doc_id = o.doc_id AND c.texto_sha = o.saida_sha) AND NOT EXISTS "
        "(SELECT 1 FROM transformacao n WHERE n.tipo = 'ocr' AND n.processo = o.processo AND n.doc_id = o.doc_id AND n.entrada_sha = "
        "o.entrada_sha AND n.criada_em > o.criada_em) AND " + _VIGENTE.format("o")).fetchall()
    out = {}
    for job, fonte, tipo, linhas in (("ocr", "texto", "pagina_escaneada", sem_ocr), ("confirmar_ocr", "ocr", "numero_ia", sem_conf)):
        for p, d, e, s in linhas:
            if chave_job(job, p, d, e) not in abertos:
                out[(tipo, p, d)] = (fonte, tipo, f"{p}|{d}", {"sha256": e, "texto_sha": s, "por": "recolher_orfaos"})
    return list(out.values())


def brancas_antigas(con) -> list[str]:
    """Jobs do E4 cuja leitura MAIS NOVA ainda é «página em branco» de antes do e4-3 (sem o teste de tinta; 145 de 160 tinham
    conteúdo). 24/12/2026: 3.437 documentos de ~1.100 processos: a porta da leitura não os aceita, com razão, e ninguém os
    relia. Refeitos, a linha nova toma o lugar da velha e eles saem daqui: não há laço."""
    return [chave_job("texto", p, d, e) for p, d, e in con.execute(
        "SELECT x.processo, x.doc_id, x.entrada_sha FROM transformacao x WHERE x.tipo = 'texto_nativo' AND "
        "x.parametros->>'perfil' = 'branca' AND coalesce(x.parametros->>'versao', 'e4-1') IN ('e4-1', 'e4-2') AND NOT EXISTS "
        "(SELECT 1 FROM transformacao n WHERE n.tipo = 'texto_nativo' AND n.processo = x.processo AND n.doc_id = x.doc_id AND "
        "n.entrada_sha = x.entrada_sha AND n.id > x.id) AND " + _VIGENTE.format("x")).fetchall()]


def recolher_orfaos(con, con_fluxo) -> dict:
    """Reemite o aviso que faltou, e o trabalho nasce pelo caminho de sempre."""
    from compliance_agent.fluxo import fila
    brancas = con_fluxo.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = 0, erro_tipo = NULL, erro_resumo = NULL, efeito = NULL, dono = NULL, "
        "prazo = NULL, concluido_em = NULL, disponivel_em = now() WHERE chave = ANY(%s) AND estado = 'feito'",
        (brancas_antigas(con),)).rowcount
    do_ocr = orfaos_ocr(con, con_fluxo)
    for fonte, tipo, chave, det in do_ocr:
        fila.emitir(con_fluxo, fonte, tipo, chave, det)
    achados = orfaos(con, con_fluxo)
    for p, aq, n in achados:
        fila.emitir(con_fluxo, "capturar", "versao_nova", p, {"aquisicao_id": aq, "n": n, "por": "recolher_orfaos"})
    return {"processos": len(achados), "documentos": sum(n for _, _, n in achados), "ocr": len(do_ocr),
            "brancas_antigas": brancas}


_PENDENTES = {
    "E4": "SELECT count(*) FROM versoes v WHERE v.hash_de = 'binario' AND NOT EXISTS (SELECT 1 FROM transformacao t "
          "WHERE t.processo = v.processo AND t.doc_id = v.doc_id AND t.tipo = 'texto_nativo' AND t.entrada_sha = v.sha256)",
    "E5": "SELECT count(*) FROM transformacao t WHERE t.tipo = 'texto_nativo' AND t.parametros->>'perfil' IN "
          "('escaneada', 'mista') AND NOT EXISTS (SELECT 1 FROM transformacao o WHERE o.processo = t.processo AND "
          "o.doc_id = t.doc_id AND o.tipo = 'ocr' AND o.entrada_sha = t.entrada_sha)",
    "E6": "SELECT count(*) FROM transformacao o WHERE o.tipo = 'ocr' AND NOT EXISTS (SELECT 1 FROM ocr_conferencia c "
          "WHERE c.processo = o.processo AND c.doc_id = o.doc_id AND c.texto_sha = o.saida_sha)",
    "E7": "SELECT count(*) FROM versoes v WHERE v.hash_de = 'binario' AND NOT EXISTS (SELECT 1 FROM arquivamento a "
          "WHERE a.processo = v.processo AND a.doc_id = v.doc_id AND a.sha256 = v.sha256)",
}


def pendentes(con, estagio: str) -> dict:
    """Quanto o estágio ainda deve, contado no PG (só lê). E6 conta também o OCR sem número (o handler decide)."""
    return {"estagio": estagio, "pendentes": con.execute(_PENDENTES[estagio]).fetchone()[0]}


# ══ 7. CLI ══════════════════════════════════════════════════════════════════════════════════════════════════════
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="E4 texto (O3.4)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("schema")
    s.add_argument("acao", choices=["aplicar", "verificar"])
    s.add_argument("--esquema")
    p = sub.add_parser("perfil")
    p.add_argument("--arquivo", required=True)
    pe = sub.add_parser("pendentes")
    pe.add_argument("--estagio", choices=sorted(_PENDENTES), required=True)
    pe.add_argument("--esquema")
    o = sub.add_parser("orfaos")
    o.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "orfaos":
        from compliance_agent.fluxo import fila
        con, cf = conectar(), fila.conectar()
        try:
            if a.aplicar:
                r = recolher_orfaos(con, cf)
            else:
                achados = orfaos(con, cf)
                r = {"processos": len(achados), "documentos": sum(n for _, _, n in achados), "ocr": len(orfaos_ocr(con, cf))}
        finally:
            con.close()
            cf.close()
        print("orfaos: " + json.dumps(r | {"aplicado": a.aplicar}, ensure_ascii=False))
        return 0
    if a.cmd == "pendentes":
        con = conectar(esquema=a.esquema)
        try:
            print(json.dumps(pendentes(con, a.estagio), ensure_ascii=False))
        finally:
            con.close()
        return 0
    if a.cmd == "perfil":
        ex = extrair(Path(a.arquivo))
        print(json.dumps({k: v for k, v in ex.items() if k != "paginas"} |
                         {"paginas": [[x["pagina"], x["perfil"], x["chars"]] for x in ex["paginas"]]},
                         ensure_ascii=False))
        return 0
    from compliance_agent import evidencias as EV
    if a.acao == "aplicar":
        aplicar_schema(EV.dsn_vigente(), a.esquema)
    con = conectar(esquema=a.esquema)
    try:
        falta = verificar_schema(con)
    finally:
        con.close()
    print(json.dumps({"esquema": A.esquema_vigente(a.esquema), "falta": falta}, ensure_ascii=False))
    return 1 if falta else 0


if __name__ == "__main__":
    sys.exit(main())
