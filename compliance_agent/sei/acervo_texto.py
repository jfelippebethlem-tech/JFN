# -*- coding: utf-8 -*-
"""Porta única para o TEXTO que o acervo guarda — separando o que o SEI serviu do que nós escrevemos.

Todo `data/sei_arquivo/<processo>/texto/NNN_*.txt` começa com uma ETIQUETA nossa:

    [Parecer 462 (74886257)] (fase: controle · tipo: parecer_juridico)

    Governo do Estado do Rio de Janeiro …

Ela existe por um bom motivo — o `.txt` fica autodescritivo e a `conferencia_captura` a usa para
saber QUAL documento é aquele quando o manifesto foi reconstruído do nome do arquivo. O custo só
apareceu ao ler os disparos dos detectores (2026-08-03):

  • **O documento passava a provar a si mesmo.** A palavra `parecer_juridico` fica DENTRO do
    texto, então o regex que pergunta "isto é manifestação jurídica?" recebe de volta a etiqueta
    que se queria conferir. Foi assim que o "Parecer de Análise para Emissão DL" — corpo inteiro
    *"Procedida a Revisão do processo"*, assinado por um Coordenador de Qualidade — passou por
    parecer. O mesmo documento já custara 71 falsos positivos ao `G3`.
  • **A etiqueta come a janela.** Mediana de 71 caracteres, p90 de 119 e **máximo medido de 478**:
    quem lê `texto[:200]` perde 36,5% da janela para o próprio rótulo, e um caso extremo apaga
    uma janela de 400 inteira.
  • **O rótulo vaza para a IA.** `doc_juizo` manda o documento para a LLM julgar e mandava junto
    a NOSSA classificação — a IA via o palpite da casa antes de opinar.

**A regra:** só o que a FONTE serviu prova algo sobre a fonte. Quem quer o rótulo pede
`etiqueta()`; todo o resto recebe `sem_etiqueta()`, que é o padrão de `ler()`.

Cuidado que custou uma medição: **nem todo `[` no começo é etiqueta.** Documentos reais começam
com colchete (`[RECEBEMOS DE PROMEFARMA MEDIC. …` de uma nota fiscal) e títulos reais têm colchete
DENTRO (`[Anexo 7 - Pesquisa_de_Satisfação-[SES_RJ] (80815818)]`). Por isso a âncora é o
PARÊNTESE que só nós escrevemos — `(fase: …)` ou `(tipo: …)` — e o casamento do título é guloso
até o último `]` da linha.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

# A raiz do acervo, ABSOLUTA. Antes cada leitor tinha a sua: `manifesto_norm` relativa ao módulo e
# surda ao ambiente, `encerramento` relativa ao DIRETÓRIO CORRENTE (rodado de fora da raiz do repo,
# todo processo saía "INDISPONÍVEL: sem manifest"). `JFN_SEI_ARQUIVO` aponta outro lugar (teste,
# réplica). Quem precisa redirecionar num teste troca o apelido do próprio módulo.
RAIZ = Path(os.environ.get("JFN_SEI_ARQUIVO")
            or Path(__file__).resolve().parents[2] / "data" / "sei_arquivo")
_RE_PASTA = re.compile(r"^(\d{6})_(\d{6})_(\d{4})$")


def numero_para_pasta(numero: str) -> str:
    """`SEI-260007/004415/2025` (com ou sem prefixo) → `260007_004415_2025`, o nome da pasta.

    Qualquer separador vira `_`: o manifesto de duas pastas antigas grafa "SEI 330020/0007".
    """
    tag = re.sub(r"\D", "_", re.sub(r"^SEI-?", "", str(numero or "").strip())).strip("_")
    return re.sub(r"_+", "_", tag)


def pasta_para_numero(pasta: str) -> str:
    """`260007_004415_2025` → `SEI-260007/004415/2025`. Formato inesperado volta como veio."""
    m = _RE_PASTA.match(str(pasta or "").strip())
    return f"SEI-{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else str(pasta or "")


def manifesto(pasta: Path | str) -> dict | None:
    """O `manifest.json` cru da pasta. `None` = sem manifest, ilegível ou não-objeto.

    `None` não é "processo sem documentos": quem chama decide entre cair no diretório, declarar
    INDISPONÍVEL ou pular — e diz qual.
    """
    try:
        man = json.loads((Path(pasta) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return man if isinstance(man, dict) else None


def mutar_manifesto(pasta: Path | str, fn, *, espera: float | None = 120):
    """Reler → `fn(man)` → gravar o `manifest.json`, sob a trava `manifest.json.lock` — a ÚNICA forma de alterar um
    manifesto que já existe. `fn` muda o dict no lugar e devolve False para não gravar. Manifesto ausente, ilegível
    ou não-objeto: nada é gravado e devolve None (não se recria índice por cima do que não se leu).

    Por quê: `sei_reparar_vazios` (OCR de minutos) e outros leitores-escritores liam o manifesto no começo e
    regravavam o objeto velho no fim — o que outro escritor (captura, arquivamento, reparo) gravou no meio sumia.
    A trava é de ARQUIVO (`fcntl`, `/proc/locks`); sem pegar a trava em `espera` s, não grava (devolve None)."""
    from compliance_agent.llm.arquivo_estado import trava
    alvo = Path(pasta) / "manifest.json"
    with trava(alvo.with_name(alvo.name + ".lock"), espera) as pegou:
        if not pegou:
            return None
        man = manifesto(pasta)
        if man is None:
            return None
        r = fn(man)
        if r is False:
            return r
        tmp = alvo.with_name(alvo.name + ".tmp")
        tmp.write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, alvo)
        return r


def foi_ocr(doc: dict) -> bool:
    """O texto da entrada veio de OCR? `sei_arquivar` grava bool; `sei_arquivar_do_cache` grava a STRING
    "True"/"False" (6.640 manifests em 20/11/2026) — e `bool("False")` é verdadeiro."""
    return str(doc.get("ocr")) == "True"

# A etiqueta canônica: `[<título>] (fase: X · tipo: Y)` (de `sei_arquivar`) ou `[<título>]
# (tipo: Y)` (de `sei_arquivar_do_cache`). O `.*` é guloso e NÃO cruza linha: pega o último `]`
# da primeira linha, o que resolve título com colchete aninhado.
_RE_ETIQUETA = re.compile(r"\A\[.*\]\s*\((?:fase|tipo):[^)\n]*\)[ \t]*\r?\n?")
# Segunda etiqueta, sem parêntese, que o escritor de PDF da íntegra deixa
# (`sei/pdf_texto.escrever_texto` grava `[titulo]\n\n{texto}`) e que sobrevive à re-extração:
# 856 documentos em 58 processos do acervo. Só se remove quando bate com o título conhecido —
# sem essa prova, um `[RECEBEMOS DE …]` de nota fiscal seria confundido com rótulo.
_RE_ETIQUETA_NUA = re.compile(r"\A\[(.*)\][ \t]*\r?\n")


# A sessão do SEI caiu e o sweep gravou a TELA DE LOGIN no lugar do documento: 53 processos inteiros (de 16.601) do
# lote de 25/07/2026, com `captura_completa: true`. Tela de login não é texto do documento — é captura a refazer.
_RE_TELA_LOGIN = re.compile(r"\A\s*GOVERNO DO ESTADO DO RIO DE JANEIRO\s+Sistema Eletr[ôo]nico de Informa[çc][õo]es\s"
                            r".{0,1200}\bACESSAR\s+Autentica[çc][ãa]o em dois fatores\s*\Z", re.S)


def tela_de_login(texto: str) -> bool:
    """O texto é a tela de login do SEI, e não um documento? Quem grava (leitor, fusão do cache, arquivador) pergunta antes."""
    return len(texto or "") < 1500 and bool(_RE_TELA_LOGIN.match(texto or ""))


def normalizar(s: str) -> str:
    """Sem acento, casefold, espaços colapsados — a comparação de texto que o pacote usa."""
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def etiqueta(texto: str) -> str:
    """A linha de rótulo que o ARQUIVO escreveu, ou "" se o texto não a tem.

    É o que a `conferencia_captura` precisa: quando o manifesto foi reconstruído a partir do nome
    do arquivo, o título perde o número do documento e só a etiqueta ainda o carrega.
    """
    m = _RE_ETIQUETA.match(texto or "")
    return m.group(0).strip() if m else ""


def sem_etiqueta(texto: str, titulo: str = "") -> str:
    """O texto que o SEI serviu — sem nenhum rótulo nosso pela frente.

    `titulo` é opcional e serve para a segunda etiqueta (a nua, sem parêntese): só se remove um
    `[X]` solitário quando `X` é reconhecidamente o título do documento.
    """
    t = _RE_ETIQUETA.sub("", texto or "", count=1).lstrip("\n")
    if titulo:
        m = _RE_ETIQUETA_NUA.match(t)
        if m and normalizar(m.group(1)) and normalizar(m.group(1)) in normalizar(titulo):
            t = t[m.end():].lstrip("\n")
    return "" if tela_de_login(t) else t


def docs_sem_etiqueta(docs: list[dict] | None) -> list[dict]:
    """Documentos com o texto livre da ETIQUETA do arquivo, normalizados uma vez na entrada; idempotente.

    A porta única (`processo_360._texto_de`) já entrega limpo; isto é cinto de segurança para quem monta a lista por conta
    própria (`lex_analise_conteudo`, `backfill_dossie_mestre`, linha de comando). A etiqueta punha a NOSSA classificação
    dentro do documento e comia até 478 caracteres de janelas de 200 (2026-08-03). Eram três cópias até 25/12/2026."""
    return [{**d, "texto": sem_etiqueta(d.get("texto") or "", str(d.get("ref") or ""))} for d in docs or [] if isinstance(d, dict)]


# Piso de teor herdado de `sei_integra_fila._arquivado_ok`: abaixo disto o arquivo não carrega
# documento, carrega resíduo. A casa já usava 40 no manifesto; aqui o mesmo número vale no disco.
MIN_CHARS_CONTEUDO = 40
# Maior etiqueta medida no acervo tem 478 caracteres, e a tela de login do SEI, 893. Arquivo acima deste tamanho tem conteúdo
# por construção e não precisa ser aberto — poupa I/O em varredura de 45 mil arquivos.
_TAMANHO_SEGURO = 1500


def tem_conteudo(caminho: Path | str, minimo: int = MIN_CHARS_CONTEUDO) -> bool:
    """O arquivo tem TEXTO DO DOCUMENTO, ou só a etiqueta que nós escrevemos?

    Medido em 2026-08-03: **10.332 dos 45.161 arquivos do acervo (22,9%) contêm apenas a
    etiqueta** — zero conteúdo — em 257 processos. Existir `.txt` nunca provou captura; é a mesma
    lição dos ~11.9k documentos que o escritor mudo deixou em branco (2026-07-23).
    """
    p = Path(caminho)
    try:
        if p.stat().st_size > _TAMANHO_SEGURO:
            return True
        return len(sem_etiqueta(p.read_text(encoding="utf-8", errors="ignore")).strip()) >= minimo
    except OSError:
        return False


def declarados(pasta: Path | str) -> list[tuple[dict, Path]]:
    """`(entrada do manifesto, arquivo .txt)` de cada documento que o MANIFESTO aponta — e só deles.

    Varrer `texto/*.txt` lê também o que sobrou de capturas anteriores: medido em 2026-08-03,
    **6.286 arquivos órfãos em 121 processos**, de um esquema de nome antigo (070002/000991/2022
    tem 486 documentos no manifesto e 1.072 arquivos na pasta). Quem varre o diretório mistura
    duas capturas do mesmo processo e conta cada documento duas vezes. O manifesto é o índice.

    Sem índice utilizável, o diretório (entrada `{}`): manifest ausente, ilegível, ou com
    `docs: []` e `texto/*.txt` intacto no disco — índice QUEBRADO, não vazio; é a mesma avaria
    que `tools/sei_reparar_manifestos` conserta (num caso, 210 documentos). Devolver [] apagaria
    documentos reais da leitura em silêncio; o diretório é a melhor evidência que há.
    """
    p = Path(pasta)
    docs = (manifesto(p) or {}).get("docs") or []
    if not docs:
        return [({}, f) for f in sorted((p / "texto").glob("*.txt"))] if (p / "texto").is_dir() else []
    fora = []
    for d in docs:
        rel = d.get("texto") if isinstance(d, dict) else None
        if rel and (p / rel).exists():
            fora.append((d, p / rel))
    return fora


def arquivos_declarados(pasta: Path | str) -> list[Path]:
    """Os `.txt` que o manifesto aponta (ver `declarados`)."""
    return [f for _, f in declarados(pasta)]


def orfaos(pasta: Path | str) -> list[Path]:
    """`.txt` na pasta que NENHUM documento do manifesto reivindica — sobra de captura anterior."""
    p = Path(pasta)
    td = p / "texto"
    if not td.is_dir() or not (p / "manifest.json").exists():
        return []
    declarados = {f.resolve() for f in arquivos_declarados(p)}
    return sorted(f for f in td.glob("*.txt") if f.resolve() not in declarados)


def docs_com_conteudo(pasta: Path | str) -> int:
    """Quantos documentos DECLARADOS têm texto de verdade em disco (não só etiqueta, não órfão)."""
    return sum(1 for f in arquivos_declarados(pasta) if tem_conteudo(f))


def etiqueta_de(pasta: Path | str, doc: dict) -> str:
    """A etiqueta do documento no acervo, lendo só a 1ª linha do arquivo (sem carregar o resto)."""
    rel = (doc or {}).get("texto")
    if not rel:
        return ""
    try:
        with (Path(pasta) / rel).open(encoding="utf-8", errors="ignore") as f:
            return etiqueta(f.readline())
    except OSError:
        return ""


def bruto(p: Path) -> str:
    """O texto do arquivo. `….json.txt` é ligação para o lateral da esteira (tools/padroes_acervo_esteira): sai o texto das páginas."""
    t = p.read_text(encoding="utf-8", errors="ignore")
    if not p.name.endswith(".json.txt"):
        return t
    d = json.loads(t)
    return d.get("texto_composto") or "\f".join(pg.get("texto") or "" for pg in d.get("paginas") or [])


_RE_NUM_TITULO = re.compile(r"\((\d{6,})\)\s*$")


@lru_cache(maxsize=16)
def _stems_por_numero(integra: Path) -> dict[str, str]:
    try:
        m = json.loads((integra / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {n[1]: Path(str(d.get("arquivo") or "")).stem for d in (m.get("docs") or [] if isinstance(m, dict) else m)
            if isinstance(d, dict) and (n := _RE_NUM_TITULO.search(str(d.get("titulo") or "")))}


def stem_no_cache(integra: Path, doc: dict) -> str | None:
    """Nome (sem extensão) do documento na captura anterior, pelo nº SEI. A posição muda entre capturas: por ela, 4.562
    documentos de 5 processos recebiam o texto de outro (01/01/2027). Sem número nos dois lados, vale a posição."""
    por_num = _stems_por_numero(integra)
    n = _RE_NUM_TITULO.search(str((doc or {}).get("titulo") or ""))
    if por_num and n:
        return por_num.get(n[1]) or None
    i = str((doc or {}).get("i", ""))
    return f"{int(i):03d}" if i.isdigit() else None


def ler(pasta: Path | str, doc: dict, teto: int | None = None) -> str:
    """Texto do documento no acervo, JÁ sem a etiqueta. Padrão correto: ninguém precisa lembrar.

    Devolve "" quando o documento não tem texto em disco — INDISPONÍVEL ≠ vazio é decisão de quem
    chama, e aqui a ausência não vira conteúdo.
    """
    rel = (doc or {}).get("texto")
    if not rel:
        return ""
    p = Path(pasta) / rel
    try:
        t = bruto(p)
    except (OSError, ValueError):
        return ""
    limpo = sem_etiqueta(t, str(doc.get("titulo") or doc.get("ref") or ""))
    return limpo if teto is None else limpo[:teto]
