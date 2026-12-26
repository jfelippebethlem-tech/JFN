# -*- coding: utf-8 -*-
"""FOTOS DE MEDIÇÃO — a foto que lastreia o atesto é reciclada? bate com o objeto? (plano #4, item 1.2)

Decisão do dono (2026-07-24): **nada pago**. Isso não custou nada ao poder de fogo, porque o achado mais
grave desta família é OBJETIVO e não precisa de IA nenhuma:

  **A MESMA foto lastreando a medição de DOIS processos diferentes.** Reciclar registro fotográfico é a
  forma clássica de "comprovar" execução que não houve. O hash perceptual (dHash) reconhece a mesma
  imagem mesmo depois de recompressão, redimensionamento e mudança de formato — 100% offline, sem custo,
  sem modelo. É evidência verificável por qualquer auditor: as duas fotos ficam apontadas lado a lado.

A camada SUBJETIVA (a foto corresponde ao objeto contratado?) exige visão, e entra por CALLABLE INJETADO
(`descrever`): em produção, um VLM **local e gratuito** — moondream2 (≈1,9 B) ou SmolVLM (256 M/500 M) em
llama.cpp, que a VM-2 já roda para o Massare. Sem `descrever` a camada fica `pendente_reprocessar` —
nunca "verde" por omissão (a análise não rodou; ausência de parecer ≠ regularidade).

HONESTIDADE: EXIF ausente NÃO é indício de fraude (quase todo anexo de processo perde EXIF ao ser
convertido para PDF e reextraído) — é registrado como limitação, não como achado. Foto repetida DENTRO do
mesmo processo é anexo duplicado, não reciclagem. Cada achado cita os arquivos e processos que o sustentam.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

LIMIAR_IGUAL = 6        # distância de Hamming (de 64 bits) até a qual duas fotos são "a mesma"
LADO_MINIMO = 200       # abaixo disso é logo/ícone/carimbo, não registro de execução
# desvio-padrão da luminância abaixo do qual a imagem é "lisa" demais para ser registro de execução.
# CALIBRADO no arquivo SEI real (2026-07-24): página em branco = 0.00; as fotos de medição reais vão de
# 21 a 95 (mediana 40). O corte em 8 fica na terra de ninguém entre os dois — não descarta foto legítima.
DESVIO_MINIMO = 8.0
# PÁGINA DE DOCUMENTO escaneada (folha de ponto, ofício, planilha impressa) vs FOTOGRAFIA. Medido no
# arquivo real: documento tem brilho ~245-253 e saturação ~0,2; as fotos de obra têm brilho 134-168 e
# saturação 38-67 — separação limpa. E 29 de 40 arquivos do diretório "fotos/" são, na verdade, páginas
# de PDF: sem este corte, o detector acusa "reciclagem" de rodapé de formulário, não de registro de obra.
BRILHO_DOCUMENTO = 200.0
SATURACAO_DOCUMENTO = 12.0
# Escaneamento CINZA (CamScanner/fotocópia): brilho 183-196, saturação 0-2,8 — abaixo do corte de brilho acima, e
# por isso a alteração contratual de um fornecedor, anexada a dois processos, virou "foto reciclada" na 1ª rodada do
# acervo inteiro (24/09/2026). Amostra de 78 fotos reais: saturação mínima p5 = 17,1, nenhuma abaixo de 12.
# Papel cinza é claro (>170); foto em preto e branco de verdade tende a ser mais escura.
BRILHO_DOCUMENTO_CINZA = 170.0
SATURACAO_DOCUMENTO_CINZA = 5.0
_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
_LADO = 9               # dHash: 9×8 pixels → 64 comparações horizontais
# Recorte da foto embutida em página de relatório fotográfico (ver `_regioes_foto`). Aferido em
# 070002_005897_2024/023_p29.jpg (INEA/DIRRAM, contrato 35/2023, 7ª medição): as 2 fotos da página
# saem nas coordenadas certas, e o cabeçalho/legenda ficam de fora.
_FUNDO_PAGINA = 235     # canal acima disso em TODOS = branco de página
_LINHA_DENSA = 0.55     # fração de não-branco que caracteriza linha de FOTO (linha de texto fica bem abaixo)
_MIN_ALTURA = 0.06      # faixa mais baixa que isto da página não é foto
_MIN_LARGURA = 0.25
_MIN_AREA_PX = 90_000   # área mínima no ORIGINAL: abaixo disso é selo/assinatura digitalizada
_COBRE_PAGINA = 0.92    # caixa maior que isto = a imagem é a própria foto, não há o que recortar
# Fundo de papel (ver `_fundo_de_papel`) — pega o escaneado BEGE que escapa do corte por saturação.
_MODO_CLARO = 190       # abaixo disso o tom dominante não é papel
_DOMINANCIA_PAPEL = 0.80
_MODO_BRANCO = 235      # fundo BRANCO de página: tabela densa domina menos, mas branco puro entrega
_DOMINANCIA_BRANCO = 0.50


def dhash(caminho) -> int | None:
    """Hash perceptual (dHash, 64 bits) — sobrevive a recompressão/redimensionamento, ao contrário do
    md5 do arquivo. None quando o arquivo não é imagem legível (degrada honesto, não quebra o sweep)."""
    try:
        from PIL import Image
        with Image.open(caminho) as im:
            g = im.convert("L").resize((_LADO, 8))
            # get_flattened_data é a API nova (Pillow ≥11); getdata sai na 14. Aceita as duas.
            px = list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    except Exception as e:  # noqa: BLE001 — arquivo corrompido/truncado/formato exótico: ignora a foto
        logger.debug("dhash falhou (%s): %s", caminho, e)
        return None
    h = 0
    for linha in range(8):
        base = linha * _LADO
        for col in range(8):
            h = (h << 1) | int(px[base + col] > px[base + col + 1])
    return h


def informativa(caminho) -> bool:
    """A imagem tem conteúdo que sirva de prova de execução?

    Falso positivo MEDIDO no arquivo SEI real (2026-07-24): 47 processos "compartilhavam" a mesma imagem
    — era **página em branco** extraída do PDF. Página em branco, fundo liso e logotipo aparecem em todo
    processo e produziriam acusação de reciclagem em massa contra o extrator, não contra o gestor.
    Reprova: lado < LADO_MINIMO (logo/ícone) ou luminância quase uniforme (branco/preto/fundo liso)."""
    try:
        from PIL import Image, ImageStat
        with Image.open(caminho) as im:
            if min(im.size) < LADO_MINIMO:
                return False
            cinza = ImageStat.Stat(im.convert("L"))
            desvio, brilho = cinza.stddev[0], cinza.mean[0]
            saturacao = ImageStat.Stat(im.convert("RGB").convert("HSV")).mean[1]
    except Exception as e:  # noqa: BLE001 — ilegível: trata como não informativa (não acusa)
        logger.debug("informativa falhou (%s): %s", caminho, e)
        return False
    if desvio < DESVIO_MINIMO:
        return False                                   # branco/preto/fundo liso
    if brilho > BRILHO_DOCUMENTO and saturacao < SATURACAO_DOCUMENTO:
        return False                                   # página de documento escaneada, não fotografia
    return True


def distancia(a: int | None, b: int | None) -> int:
    """Hamming entre dois dHash. 64 (máximo) quando algum é inválido — nunca 'igual' por omissão."""
    if a is None or b is None:
        return 64
    return bin(a ^ b).count("1")


def exif_resumo(caminho) -> dict:
    """Data/câmera/GPS do EXIF, quando houver. Ausência é LIMITAÇÃO, não achado: anexo de processo
    costuma perder EXIF na conversão para PDF e na reextração."""
    dados: dict = {"tem_exif": False, "data": None, "camera": None, "gps": False}
    try:
        from PIL import Image
        with Image.open(caminho) as im:
            ex = getattr(im, "_getexif", lambda: None)() or {}
        if ex:
            dados["tem_exif"] = True
            dados["data"] = ex.get(36867) or ex.get(306)
            dados["camera"] = ex.get(272) or ex.get(271)
            dados["gps"] = bool(ex.get(34853))
    except Exception as e:  # noqa: BLE001 — EXIF é best-effort; nunca derruba a análise
        logger.debug("exif falhou (%s): %s", caminho, e)
    dados["observacao"] = (
        "EXIF presente — data/câmera podem ser confrontadas com o período medido."
        if dados["tem_exif"] else
        "Sem EXIF: a conversão para PDF costuma removê-lo, então a ausência NÃO é indício de fraude — "
        "apenas impede datar a foto por metadado.")
    return dados


def _arquivadas(fotos: Path) -> dict[str, Path]:
    """`fotos/` que o zelador levou ao HD2 pela porta única (5/12/2026): relativo → cópia no cache, conferida."""
    import sqlite3
    import tarfile
    from compliance_agent import armazenamento
    try:
        return {str(p.relative_to(armazenamento.cache_frio() / str(fotos).lstrip("/"))): p
                for p in armazenamento.obter_pasta(fotos)}
    except (OSError, sqlite3.Error, tarfile.TarError, armazenamento.ErroArmazenamento) as e:  # porta fora: só o disco
        logger.warning("fotos arquivadas de %s indisponíveis pela porta: %s", fotos, e)
        return {}


def _fotos_do_processo(dir_processo: Path) -> list[Path]:
    """As imagens do processo: as do disco somadas às que a porta guardou (o disco vence no mesmo nome)."""
    base = Path(dir_processo)
    fotos = base / "fotos"
    alvo = fotos if fotos.is_dir() else base
    tem = {str(p.relative_to(alvo)): p for p in alvo.rglob("*") if p.is_file() and p.suffix.lower() in _EXTS}
    for rel, p in _arquivadas(fotos).items():
        if p.suffix.lower() in _EXTS:
            tem.setdefault(rel, p)
    return [tem[k] for k in sorted(tem)]


_NO_HD = "it-campo"                       # quem enxerga o HD2; daqui se chega por ssh
_ORIGEM_NO_INDICE = {"it-campo:/mnt/c/": "it-campo:C:/", "vm2-ts:/home/ubuntu/arquivo_frio/": "vm2:~/arquivo_frio/"}
_tentadas: dict[str, float] = {}          # processo → quando o HD não respondeu ou não tinha (não insiste a cada foto)
_TENTAR_DE_NOVO_S = 600
_LOTE_BYTES = 100_000_000                 # por ida ao HD: há processo com 883 MB de páginas frias
# roda onde o HD está: UM tar na saída com os arquivos pedidos (soltos ou membros de pacote), nomeados 0, 1, 2…
_LEITOR_DO_HD = """
import io, sys, tarfile
from pathlib import Path
raiz, pedidos = Path(RAIZ), PEDIDOS
sai = tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
def por(n, corpo):
    i = tarfile.TarInfo(str(n)); i.size = len(corpo); sai.addfile(i, io.BytesIO(corpo))
if not raiz.is_dir():
    sys.exit("HD fora: " + str(raiz))
pacotes = {}
for n, (rel, membro) in enumerate(pedidos):
    if membro is not None:
        pacotes.setdefault(rel, {})[membro] = n
    elif (raiz / rel).is_file():
        por(n, (raiz / rel).read_bytes())
for rel, membros in pacotes.items():
    if not (raiz / rel).is_file():
        continue
    with tarfile.open(raiz / rel) as t:
        for m in t:
            if m.name in membros:
                por(membros.pop(m.name), t.extractfile(m).read())
                if not membros:
                    break
sai.close()
"""


def _onde_esta_hoje(destinos: list[str]) -> dict[str, tuple[str, str | None]]:
    """`destino` anotado no registro → (caminho relativo ao HD2, membro do pacote). A cópia anotada mudou de lugar duas
    vezes (C: do it-campo e VM-2 → HD2): quem sabe onde ficou é `externos`, do índice da porta."""
    from compliance_agent import armazenamento
    achado: dict[str, tuple[str, str | None]] = {}
    chave = {}
    for d in destinos:
        if "/JFN-Frio/" in d:                                       # já no HD (D: antigo ou F:): mesmo layout no HD2
            achado[d] = (d.split("/JFN-Frio/", 1)[1], None)
        for de, para in _ORIGEM_NO_INDICE.items():
            if d.startswith(de):
                chave[para + d[len(de):]] = d
    for db in armazenamento.bancos() if chave else []:
        con = armazenamento.conectar(db)
        try:
            for k, d in chave.items():
                r = con.execute("SELECT onde FROM externos WHERE caminho_original=? AND onde LIKE 'hd2:%'", (k,)).fetchone()
                if r and d not in achado:
                    rel, _, membro = r["onde"][len("hd2:"):].partition("#")
                    achado[d] = (rel, membro or None)
        finally:
            con.close()
    return achado


def _tar_do_hd(pedidos: list[tuple[str, str | None]]) -> bytes:
    import subprocess
    import sys
    from compliance_agent import armazenamento
    script = _LEITOR_DO_HD.replace("RAIZ", ascii(str(armazenamento.HD_EXTERNO)), 1).replace("PEDIDOS", ascii(pedidos), 1)
    cmd = [sys.executable, "-"] if armazenamento.maquina() == "itcampo" else [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", _NO_HD, "wsl -d Ubuntu -e python3 -"]
    r = subprocess.run(cmd, input=script.encode(), capture_output=True, timeout=600)
    if r.returncode:
        raise OSError(f"{_NO_HD}: rc={r.returncode} {r.stderr[-200:]!r}")
    return r.stdout


def _registradas(dir_processo: Path) -> dict[str, dict]:
    """As páginas que saíram daqui por `sei_fotos_frio` e `sei_compactar`, pelos registros da pasta: relativo → item."""
    itens: dict[str, dict] = {}
    for reg in ("compactado.json", "fotos_frio.json"):
        try:
            lidos = json.loads((dir_processo / reg).read_text(encoding="utf-8")).get("itens") or []
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError) as e:
            logger.warning("%s de %s ilegível: %s", reg, dir_processo, e)
            continue
        itens.update({i["arquivo"]: i for i in lidos if i.get("destino") and i.get("sha256")})
    return itens


def _do_registro(dir_processo: Path, rel: str) -> Path | None:
    """`rel` pela cópia fria anotada no registro da pasta, conferida pelo sha256 de lá. 26/12/2026: `foto_local` só
    conhecia o disco e a porta — 241.924 páginas de 1.347 processos estavam no HD2 e voltavam como inexistentes.
    Uma ida traz a página, as do mesmo documento e as demais do processo, nessa ordem, até `_LOTE_BYTES`, para o cache."""
    import io
    import sqlite3
    import subprocess
    import tarfile
    from compliance_agent import armazenamento
    itens = _registradas(dir_processo)
    if rel not in itens:
        return None
    base = armazenamento.cache_frio() / str(dir_processo.absolute()).lstrip("/")
    if (base / rel).is_file():
        return base / rel
    if time.monotonic() - _tentadas.get(str(dir_processo), float("-inf")) < _TENTAR_DE_NOVO_S:
        return None
    try:
        doc = Path(rel).name.split("_")[0]
        lista, soma = [], 0
        for r in sorted(itens, key=lambda x: (x != rel, Path(x).name.split("_")[0] != doc, x)):
            soma += itens[r].get("bytes") or itens[r].get("bytes_antes") or 0
            if lista and soma > _LOTE_BYTES:
                break
            if not (base / r).is_file():
                lista.append((r, itens[r]))
        onde = _onde_esta_hoje([i["destino"] for _, i in lista])
        lista = [(r, i, onde[i["destino"]]) for r, i in lista if i["destino"] in onde]
        if lista and lista[0][0] == rel:
            with tarfile.open(fileobj=io.BytesIO(_tar_do_hd([o for _, _, o in lista]))) as tf:
                for m in tf:
                    r, i, _ = lista[int(m.name)]
                    corpo = tf.extractfile(m).read()
                    if hashlib.sha256(corpo).hexdigest() != i["sha256"]:
                        logger.warning("%s/%s: a cópia do HD2 não confere com o sha256 do registro", dir_processo, r)
                        continue
                    (base / r).parent.mkdir(parents=True, exist_ok=True)
                    tmp = (base / r).with_name(f"{Path(r).name}.{os.getpid()}.parcial")
                    tmp.write_bytes(corpo)
                    tmp.replace(base / r)
    except (OSError, subprocess.SubprocessError, sqlite3.Error, tarfile.TarError, armazenamento.ErroArmazenamento) as e:
        logger.warning("página fria %s/%s INDISPONÍVEL agora (it-campo ou HD2 fora?): %s", dir_processo, rel, e)
    if (base / rel).is_file():
        return base / rel
    _tentadas[str(dir_processo)] = time.monotonic()
    return None


def foto_local(dir_processo, rel: str, buscar_fria: bool = True) -> Path | None:
    """O arquivo do manifesto (`fotos/NNN_pPP.jpg`) como está HOJE: o próprio, a versão compacta `.webp` que
    `tools/sei_compactar` deixou no lugar da página (original no it-campo, ver `compactado.json`), ou a cópia que a
    porta única trouxe do HD2 (5/12/2026), ou a cópia fria anotada em `fotos_frio.json`/`compactado.json`
    (`buscar_fria=False` em quem só conta: não vai ao HD2 por isso)."""
    p = Path(dir_processo) / rel
    for c in (p, p.with_suffix(".webp")):
        if c.is_file():
            return c
    if Path(rel).parts[:1] == ("fotos",):
        arq = _arquivadas(Path(dir_processo) / "fotos")
        sub = str(Path(*Path(rel).parts[1:]))
        for c in (sub, str(Path(sub).with_suffix(".webp"))):
            if c in arq:
                return arq[c]
    return _do_registro(Path(dir_processo), rel) if buscar_fria else None


_RESSALVA = ("indício a apurar, não acusação; INDISPONÍVEL ≠ irregular; ausência de EXIF não é vício; "
             "presunção de legitimidade")



# Limiares medidos no acervo (2026-07-25). Frouxos de proposito: perder uma foto
# custa uma verificacao a menos; aceitar uma tabela custa um laudo falso.
# Limiares MEDIDOS no acervo (2026-07-25, 140 arquivos), nao chutados:
#            saturacao mediana   meio-tom mediano
#   foto           50,3               0,77
#   documento       0,8               0,11
# Duas ordens de grandeza separam os dois. A 1a versao usou 14 / 0,22 com OU e nao
# rejeitou NADA — texto antialiasado tem meio-tom de sobra, e o OU basta um passar.
# Agora e E, com o corte no vale entre as duas distribuicoes.
_MIN_SATURACAO = 18.0      # p90 do documento e 15,6; mediana da foto e 50,3
_MIN_MEIO_TOM = 0.35       # p10 da foto e 0,60; mediana do documento e 0,11


def _parece_fotografia(im_reduzida, caixa) -> bool:
    """A regiao tem conteudo FOTOGRAFICO, ou e tabela/texto denso?

    Densidade de pixel escuro nao separa os dois — tabela e tao densa quanto foto, e
    foi por isso que nota fiscal e planilha de medicao entravam como "fotografia".
    Aqui decide o conteudo tonal: saturacao media (foto tem cor) e fracao de
    meio-tom (foto tem gradiente; texto e preto-ou-branco).

    Degrada honesto: qualquer falha devolve True — o comportamento anterior — porque
    perder uma foto e menos grave que descartar em silencio.
    """
    try:
        import numpy as np

        x0, y0, x1, y1 = (max(0, int(v)) for v in caixa)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return False
        rec = im_reduzida.convert("RGB").crop((x0, y0, x1, y1))
        sat = float(np.asarray(rec.convert("HSV"))[:, :, 1].mean())
        cinza = np.asarray(rec.convert("L"))
        meio = float(((cinza > 60) & (cinza < 205)).mean())
        # E, nao OU: texto antialiasado passa sozinho no meio-tom, e a saturacao
        # sozinha deixa passar carimbo colorido em pagina branca.
        return sat >= _MIN_SATURACAO and meio >= _MIN_MEIO_TOM
    except Exception:  # noqa: BLE001 — foto e acessorio: nunca derruba a analise
        return True

def _regioes_foto(im, _amostra: int = 420) -> list[tuple[int, int, int, int]]:
    """Caixas das fotografias EMBUTIDAS numa página de relatório fotográfico.

    Lista vazia = o arquivo já É a fotografia (ou é só texto) — hasheie a imagem inteira.

    Existe porque a medição de obra costuma chegar como RELATÓRIO FOTOGRÁFICO: uma página com
    cabeçalho do órgão, número da medição, período, e as fotos DENTRO dela. Hashear o arquivo
    compara o MODELO da página, não a foto — falha nos dois sentidos (mesma foto em páginas
    diferentes não casa; páginas do mesmo modelo com fotos diferentes casam).

    Fundo de página é quase-branco: a projeção da máscara de não-branco por linha acha as faixas
    de foto, e a projeção por coluna dentro da faixa acha as bordas laterais."""
    import numpy as np
    W, H = im.size
    p = im.copy()
    p.draft("RGB", (_amostra, _amostra))           # decodifica reduzido: o JPEG nem chega inteiro
    p.thumbnail((_amostra, _amostra))
    nb = np.asarray(p.convert("RGB")).min(axis=2) < _FUNDO_PAGINA
    h, w = nb.shape

    faixas, ini = [], None
    for y, dens in enumerate(list(nb.mean(axis=1)) + [0.0]):
        if dens >= _LINHA_DENSA and ini is None:
            ini = y
        elif dens < _LINHA_DENSA and ini is not None:
            if (y - ini) >= _MIN_ALTURA * h:
                faixas.append((ini, y))
            ini = None

    caixas = []
    for y0, y1 in faixas:
        xs = np.flatnonzero(nb[y0:y1].mean(axis=0) >= _LINHA_DENSA)
        if not len(xs) or (xs[-1] + 1 - xs[0]) < _MIN_LARGURA * w:
            continue
        c = (round(int(xs[0]) * W / w), round(y0 * H / h),
             round((int(xs[-1]) + 1) * W / w), round(y1 * H / h))
        area = (c[2] - c[0]) * (c[3] - c[1])
        if _MIN_AREA_PX <= area < _COBRE_PAGINA * W * H:   # cobrir a página inteira = é a própria foto
            # A densidade sozinha nao distingue FOTO de TABELA: as duas sao densas.
            # Medido em 2026-07-25: o detector devolvia nota fiscal e planilha de
            # medicao como se fossem fotografia, e a pericia "conferia a entrega"
            # contra uma tabela. O que separa e o CONTEUDO TONAL — foto tem cor e
            # meio-tom continuo; texto e tinta escura sobre branco, quase sem
            # saturacao e com histograma bimodal.
            if _parece_fotografia(p, (round(c[0] * w / W), round(c[1] * h / H),
                                      round(c[2] * w / W), round(c[3] * h / H))):
                caixas.append(c)
    return caixas


def _fundo_de_papel(cinza) -> bool:
    """Papel é papel: UM tom de fundo claro dominando a imagem, com marcas escuras em cima.

    O corte por saturação (`SATURACAO_DOCUMENTO`) só pega documento CINZA. Papel envelhecido é
    bege — saturação 38-40, passava como fotografia — e foi assim que duas folhas de ponto do
    HEGV (CTI ADULTO 2 · Cardiologia) viraram um par de "reciclagem" na varredura do acervo.
    Aqui a cor não importa: mede-se a dominância do MODO do histograma, seja o papel branco,
    bege ou amarelado.

    Medido no acervo (500 imagens ao acaso): a dominância é bimodal, com a massa de papel em
    0,80-1,00. As folhas do HEGV dão 0,91; fotografias de campo verificadas a olho dão 0,30.

    **Perda declarada:** foto de superfície clara e uniforme (parede recém-pintada, céu limpo)
    pode cair aqui e ficar fora do índice de reciclagem. É o lado certo para errar — alarme
    vermelho falso contamina a fila do fiscal; uma foto a menos no índice só deixa de achar."""
    h = cinza.histogram()
    tot = sum(h) or 1
    modo = max(range(256), key=lambda i: h[i])
    if modo < _MODO_CLARO:
        return False
    dom = sum(h[max(0, modo - 18):modo + 19]) / tot
    return dom >= _DOMINANCIA_PAPEL or (modo >= _MODO_BRANCO and dom >= _DOMINANCIA_BRANCO)


def _hashear(im) -> int | None:
    """dHash de UMA fotografia já aberta; None quando a imagem não serve como registro de execução."""
    from PIL import ImageStat
    if min(im.size) < LADO_MINIMO:
        return None
    cinza = im.convert("L")
    st = ImageStat.Stat(cinza)
    if st.stddev[0] < DESVIO_MINIMO:
        return None                                # branco/preto/fundo liso
    sat = ImageStat.Stat(im.convert("RGB").convert("HSV")).mean[1]
    if st.mean[0] > BRILHO_DOCUMENTO and sat < SATURACAO_DOCUMENTO:
        return None                                # página de documento escaneada, não fotografia
    if st.mean[0] > BRILHO_DOCUMENTO_CINZA and sat < SATURACAO_DOCUMENTO_CINZA:
        return None                                # escaneamento cinza (fotocópia/CamScanner) de documento
    if _fundo_de_papel(cinza):
        return None                                # papel AMARELADO: escapava do corte por saturação
    g = cinza.resize((_LADO, 8))
    px = list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    h = 0
    for linha in range(8):
        base = linha * _LADO
        for col in range(8):
            h = (h << 1) | int(px[base + col] > px[base + col + 1])
    return h


def _triar_e_hashear(caminho) -> list[int]:
    """Filtro + hash em UMA passada. Decodificar a imagem é o custo dominante: manter `informativa()` e
    `dhash()` separados fazia TRÊS decodificações por arquivo, e o sweep das 5,5 mil fotos passava de dez
    minutos.

    Devolve UM hash por FOTOGRAFIA do arquivo — normalmente uma (a imagem inteira), mas página de
    relatório fotográfico traz várias embutidas, e cada uma vira um item do índice. Lista vazia = nada
    no arquivo serve como registro de execução."""
    try:
        from PIL import Image
        with Image.open(caminho) as im:
            alvos = [im.crop(c) for c in _regioes_foto(im)] or [im]
            return [h for h in (_hashear(a) for a in alvos) if h is not None]
    except Exception as e:  # noqa: BLE001 — ilegível/corrompida: fora do índice (não acusa)
        logger.debug("triagem de imagem falhou (%s): %s", caminho, e)
        return []


def indexar(dirs_processos) -> tuple[dict, int]:
    """({dhash: [{processo, arquivo}]}, n_descartadas) — só imagens INFORMATIVAS entram no índice."""
    idx: dict[int, list[dict]] = {}
    descartadas = 0
    for d in dirs_processos or []:
        d = Path(d)
        for f in _fotos_do_processo(d):
            hs = _triar_e_hashear(f)
            if not hs:
                descartadas += 1
                continue
            for i, h in enumerate(hs):
                item = {"processo": d.name, "arquivo": str(f)}
                if len(hs) > 1:                    # foto embutida: dizer QUAL, senão a prova fica vaga
                    item["foto_na_pagina"] = i + 1
                idx.setdefault(h, []).append(item)
    return idx, descartadas


def _cobertura(dirs_processos, idx: dict) -> dict:
    """De quantos processos este veredito realmente fala.

    Medido no acervo em 25/07/2026: dos 2.051 processos com pasta `fotos/`, **1.929 (94%) têm a
    pasta VAZIA**, e de 122 com arquivo, 29 só têm página em branco — sobram 93 com imagem
    aproveitável. Dizer "2.051 processos, nenhuma reciclagem" seria falar por 2.051 quando se
    olhou 93.

    E isso NÃO é falha de captura: os 2.050 manifestos declaram `fotos_total`, 1.947 declaram
    ZERO fotos, e não há um só caso de foto declarada e não baixada. São processos de pagamento
    e liquidação, que não têm relatório fotográfico. O detector alcança tudo o que existe — só
    não pode fingir que 2.051 é o tamanho do que ele examinou."""
    dirs = [Path(d) for d in (dirs_processos or [])]
    com_arquivo = sum(1 for d in dirs if _fotos_do_processo(d))
    com_foto = len({o["processo"] for v in idx.values() for o in v})
    return {"processos_pedidos": len(dirs), "com_arquivo": com_arquivo, "com_foto_utilizavel": com_foto,
            "sem_arquivo": len(dirs) - com_arquivo,
            "observacao": (
                f"o confronto alcançou {com_foto} processo(s) com fotografia utilizável, de "
                f"{len(dirs)} pedido(s): {len(dirs) - com_arquivo} não têm arquivo capturado e "
                f"{max(0, com_arquivo - com_foto)} só trouxeram papel ou página em branco. "
                "Ausência de reciclagem NÃO se estende aos processos não alcançados.")}


# ── confirmação por assinatura INDEPENDENTE ─────────────────────────────────────────────────────────────
# O dHash tem 64 bits: no acervo inteiro (4.998 fotos, 24/09/2026) ele juntou uma página de relatório fotográfico
# (hidrante, porta corta-fogo) com a cópia autenticada de um documento pessoal — imagens sem nada em comum. Grupo
# de "reciclagem" agora só vale se a MESMA região também bater numa 2ª medida, que não compartilha o viés do
# dHash: miniatura 16×16 em cinza com correlação normalizada ≥ NCC_MIN e cor média a menos de COR_MAX.
NCC_MIN = 0.90
COR_MAX = 20.0          # RMS por célula da grade 8×8×RGB (idênticos: 0,6–1,0; fotos diferentes parecidas: ~49)


def _alvo_do_hash(caminho, h: int):
    """A região (ou a imagem inteira) do arquivo cujo dHash é `h` — a mesma que entrou no índice."""
    from PIL import Image
    with Image.open(caminho) as im:
        im.load()
        for a in ([im.crop(c) for c in _regioes_foto(im)] or [im]):
            if _hashear(a) == h:
                return a.convert("RGB")
    return None


def _assinatura2(caminho, h: int):
    from PIL import Image
    try:
        a = _alvo_do_hash(caminho, h)
    except (OSError, ValueError, Image.DecompressionBombError) as e:  # ilegível agora: não confirma (não acusa)
        logger.debug("assinatura 2 falhou (%s): %s", caminho, e)
        return None
    if a is None:
        return None
    return _assinatura_da_imagem(a)


def _assinatura_da_imagem(a):
    """2ª e 3ª assinaturas de uma região JÁ recortada (as mesmas de `_assinatura2`) — o índice do acervo as calcula
    na mesma passada do dHash, sem reabrir o arquivo na confirmação."""
    a = a.convert("RGB")
    g16 = a.convert("L").resize((16, 16))
    cinza = list(g16.get_flattened_data() if hasattr(g16, "get_flattened_data") else g16.getdata())
    m = sum(cinza) / len(cinza)
    v = [x - m for x in cinza]
    n = sum(x * x for x in v) ** 0.5 or 1.0
    # cor CÉLULA A CÉLULA (grade 8×8×RGB), não a média global: com a média, um caminhão laranja e um azul de
    # composição parecida confirmavam (Geo Ambiental, 27/09/2026 — RMS por célula 48,7 × 0,6–1,0 nos idênticos)
    c8 = a.resize((8, 8))
    celulas = [x for px in (c8.get_flattened_data() if hasattr(c8, "get_flattened_data") else c8.getdata()) for x in px]
    return [x / n for x in v], celulas, _fina(a)


# 3ª assinatura, FINA (18/11/2026, acervo inteiro). Página com FUNDO de imagem (relatório socioambiental do INEA,
# "Limpa Rios", 070002_005874_2024) não tem branco para `_regioes_foto` recortar: a região vira a faixa inteira, com
# o CABEÇALHO grande e as fotos pequenas. Na miniatura 16×16 o cabeçalho domina e páginas com fotos DIFERENTES
# confirmavam (e páginas de texto sobre a marca d'água também). Aqui: 48×48 normalizada, fração de pixels que
# divergem mais de 0,5 desvio, no melhor de ±2 px de deslocamento (o recorte da mesma foto em páginas diferentes
# varia alguns pixels). Medido: mesma foto ≤ 0,062; cabeçalho igual + fotos diferentes 0,26–0,28; texto 0,30.
FINO_LADO = 48
FINO_DESLOC = 2
FINO_MAX = 0.15


def _fina(a):
    import numpy as np
    from PIL import Image
    g = np.asarray(a.convert("L").resize((FINO_LADO, FINO_LADO), Image.BILINEAR), dtype=np.float32)
    return ((g - g.mean()) / (g.std() + 1e-6)).astype(np.float16)


def _divergencia_fina(f1, f2) -> float:
    import numpy as np
    a, b = np.asarray(f1, dtype=np.float32), np.asarray(f2, dtype=np.float32)
    n, s, melhor = a.shape[0], FINO_DESLOC, 1.0
    for dy in range(-s, s + 1):
        for dx in range(-s, s + 1):
            pa = a[max(0, dy):n + min(0, dy), max(0, dx):n + min(0, dx)]
            pb = b[max(0, -dy):n + min(0, -dy), max(0, -dx):n + min(0, -dx)]
            melhor = min(melhor, float((np.abs(pa - pb) > 0.5).mean()))
    return melhor


def _confirma(s1, s2) -> bool:
    if not s1 or not s2:
        return False
    ncc = sum(x * y for x, y in zip(s1[0], s2[0]))
    rms = (sum((x - y) ** 2 for x, y in zip(s1[1], s2[1])) / max(1, len(s1[1]))) ** 0.5
    if ncc < NCC_MIN or rms > COR_MAX:
        return False
    if len(s1) > 2 and len(s2) > 2 and s1[2] is not None and s2[2] is not None:   # índice antigo: só 2 medidas
        return _divergencia_fina(s1[2], s2[2]) <= FINO_MAX
    return True


def _confirmar_grupo(ocorrencias: list[dict]) -> list[dict]:
    """Mantém só as ocorrências que batem na 2ª assinatura com ao menos uma de OUTRO processo."""
    sig = [_assinatura2(o["arquivo"], o["_h"]) for o in ocorrencias]
    ok = set()
    for i in range(len(ocorrencias)):
        for j in range(i + 1, len(ocorrencias)):
            if ocorrencias[i]["processo"] != ocorrencias[j]["processo"] and _confirma(sig[i], sig[j]):
                ok.update((i, j))
    return [ocorrencias[i] for i in sorted(ok)]


def reciclagem(dirs_processos, *, limiar: int = LIMIAR_IGUAL) -> dict:
    """MESMA foto em processos DIFERENTES — veredito resolvido.

    Agrupa por proximidade de hash (não por igualdade exata), para pegar a mesma imagem recomprimida.
    Repetição dentro do MESMO processo é ignorada: anexo duplicado é rotina, não indício."""
    idx, descartadas = indexar(dirs_processos)
    cob = _cobertura(dirs_processos, idx)
    if not idx:
        return {"grau": "nao_aplicavel", "n_fotos": 0, "n_grupos": 0, "grupos": [],
                "n_descartadas_nao_informativas": descartadas, "cobertura": cob,
                "resumo": "Nenhuma foto de medição capturada nestes processos — não há o que confrontar.",
                "acao": "capturar as fotos de medição (sei_consultar) e reavaliar",
                "ressalva": _RESSALVA, "fonte": "foto_medicao (dHash, offline)"}
    hashes = list(idx)
    # BUCKETING (princípio da gaveta) — comparar todos contra todos é O(n²) e não termina em volume real
    # (5.5 mil fotos ⇒ ~15 milhões de comparações; medido: não concluiu). Dois hashes a distância ≤ 6 têm,
    # por gaveta, ao menos 2 dos 8 bytes IDÊNTICOS — então basta comparar quem compartilha algum byte na
    # mesma posição. Mesmo resultado, custo de uma fração.
    baldes: dict[tuple[int, int], list[int]] = {}
    for h in hashes:
        for pos in range(8):
            baldes.setdefault((pos, (h >> (pos * 8)) & 0xFF), []).append(h)
    usado: set[int] = set()
    grupos = []
    nao_confirmados = 0                            # o dHash juntou, a 2ª assinatura não confirmou
    for h in hashes:
        if h in usado:
            continue
        candidatos = {c for pos in range(8)
                      for c in baldes.get((pos, (h >> (pos * 8)) & 0xFF), ()) if c != h}
        bloco = [h]
        for h2 in candidatos:
            if h2 not in usado and distancia(h, h2) <= limiar:
                bloco.append(h2)
                usado.add(h2)
        usado.add(h)
        ocorrencias = [{**o, "_h": hh} for hh in bloco for o in idx[hh]]
        if len({o["processo"] for o in ocorrencias}) > 1:   # só é RECICLAGEM entre processos distintos
            confirmadas = _confirmar_grupo(ocorrencias)
            processos = {o["processo"] for o in confirmadas}
            if len(processos) > 1:
                grupos.append({"n_processos": len(processos),
                               "ocorrencias": [{k: v for k, v in o.items() if k != "_h"} for o in confirmadas]})
            else:
                nao_confirmados += 1
    n_fotos = sum(len(v) for v in idx.values())
    if not grupos:
        return {"grau": "verde", "n_fotos": n_fotos, "n_grupos": 0, "grupos": [],
                "n_descartadas_nao_informativas": descartadas, "cobertura": cob,
                "n_pares_dhash_nao_confirmados": nao_confirmados,
                "resumo": f"{n_fotos} foto(s) analisada(s): nenhuma imagem se repete entre processos "
                          "distintos (sem indício de registro fotográfico reciclado).",
                "acao": "", "ressalva": _RESSALVA, "fonte": "foto_medicao (dHash, offline)"}
    total = sum(len(g["ocorrencias"]) for g in grupos)
    return {"grau": "vermelho", "n_fotos": n_fotos, "n_grupos": len(grupos), "grupos": grupos,
            "n_descartadas_nao_informativas": descartadas, "cobertura": cob,
            "n_pares_dhash_nao_confirmados": nao_confirmados,
            "resumo": (f"{len(grupos)} imagem(ns) aparece(m) em MAIS DE UM PROCESSO ({total} ocorrências "
                       f"em {n_fotos} fotos): o mesmo registro fotográfico lastreia medições de processos "
                       "diferentes — indício GRAVE de comprovação reciclada, a confirmar nos autos."),
            "acao": "confrontar as fotos apontadas e a medição de cada processo antes de qualquer peça",
            "ressalva": _RESSALVA, "fonte": "foto_medicao (dHash, offline)"}


# ───────────────────── coerência foto × objeto (VLM local e gratuito, injetado) ─────────────────────
def _tokens(txt: str) -> set[str]:
    from compliance_agent.objeto_similaridade import tokens
    return set(tokens(txt or ""))


_PROMPT_VISAO = (
    "Você audita a MEDIÇÃO de um contrato público a partir da foto anexada ao processo. Descreva "
    "OBJETIVAMENTE, em português, em até 3 frases: (1) que lugar, obra ou objeto aparece; (2) que "
    "serviço, equipamento ou material está visível, e em que estado; (3) se há placa, régua, "
    "identificação de local ou data na imagem. Use substantivos concretos (asfalto, dragagem, poste, "
    "escavadeira, tubulação, prédio). Se a imagem não permitir dizer, escreva NÃO É POSSÍVEL AFIRMAR. "
    "Nunca invente o que não está visível.")


def descrever_com_visao(caminho, *, max_tokens: int = 260) -> str:
    """`descrever` pronto para `avaliar_fotos`: lê a FOTOGRAFIA e devolve texto em português.

    Devolve '' quando o arquivo não é fotografia (página de texto, papel escaneado) — e isso é
    deliberado: `coerencia_objeto` só conta descrição não vazia, então documento fica FORA da conta
    em vez de virar um 'verde' comprado com descrição de formulário. Se nada no processo for foto,
    o veredito fica `pendente_reprocessar`, que é a verdade.

    Página de relatório fotográfico é descrita FOTO A FOTO (ver `_regioes_foto`), não como página.

    Custo: passa por `llm.visao`, que tem teto (`JFN_VISAO_TETO`) e kill-switch (`JFN_VISAO_OFF`).
    Falha de provedor devolve '' — visão é enriquecimento e não derruba a camada objetiva."""
    import io

    from compliance_agent.llm import visao
    try:
        from PIL import Image
        with Image.open(caminho) as im:
            alvos = [im.crop(c) for c in _regioes_foto(im)] or [im.copy()]
            alvos = [a for a in alvos if _hashear(a) is not None]   # mesma triagem do índice
            if not alvos:
                return ""
            partes = []
            for i, a in enumerate(alvos):
                buf = io.BytesIO()
                a.convert("RGB").save(buf, "JPEG", quality=85)
                r = visao.descrever(buf.getvalue(), _PROMPT_VISAO, max_tokens=max_tokens)
                if r.get("ok"):
                    rot = f"Foto {i + 1} da página: " if len(alvos) > 1 else ""
                    partes.append(rot + r["texto"].strip())
            return "\n".join(partes)
    except Exception as e:  # noqa: BLE001 — leitura visual é enriquecimento, nunca derruba a análise
        logger.debug("descrição visual falhou (%s): %s", caminho, e)
        return ""


def coerencia_objeto(descricoes: list[dict], objeto: str) -> dict:
    """A descrição da foto (produzida pelo VLM) conversa com o objeto contratado? Determinístico sobre a
    descrição: compara os termos DISCRIMINANTES do objeto com os da foto (reusa o vocabulário do
    fracionamento — fonte única). Sem descrição → pendente_reprocessar (nunca verde por omissão)."""
    validas = [d for d in descricoes if d.get("descricao")]
    if not validas:
        return {"grau": "pendente_reprocessar", "coerente": None, "descricoes": descricoes,
                "resumo": "A leitura visual das fotos não foi executada — a correspondência entre a foto "
                          "e o objeto contratado continua PENDENTE (não é 'verde').",
                "acao": "rodar a leitura visual (`descrever=descrever_com_visao`) e reavaliar"}
    alvo = _tokens(objeto)
    if not alvo:
        return {"grau": "pendente_captura", "coerente": None, "descricoes": descricoes,
                "resumo": "Objeto contratado não informado/insuficiente — sem ele não se afirma nem se "
                          "nega a correspondência da foto.",
                "acao": "informar o objeto do contrato e reavaliar"}
    sem_relacao = [d for d in validas if not (alvo & _tokens(d["descricao"]))]
    if not sem_relacao:
        return {"grau": "verde", "coerente": True, "descricoes": descricoes,
                "resumo": "As fotos descrevem elementos compatíveis com o objeto contratado.", "acao": ""}
    grau = "vermelho" if len(sem_relacao) == len(validas) else "amarelo"
    return {"grau": grau, "coerente": False, "descricoes": descricoes,
            "sem_relacao": [d["arquivo"] for d in sem_relacao],
            "resumo": (f"{len(sem_relacao)} de {len(validas)} foto(s) descrevem cena SEM relação aparente "
                       f"com o objeto contratado ('{objeto[:80]}') — indício a verificar; a leitura "
                       "automática pode errar e a foto pode retratar etapa não descrita no objeto."),
            "acao": "conferir manualmente as fotos apontadas contra o boletim de medição"}


def _amostra_para_ler(fotos: list, teto: int) -> set:
    """Quais fotos mandar para a leitura visual quando o processo tem mais que o teto.

    Amostra ESPAÇADA sobre a lista ordenada — os anexos vêm em ordem de juntada, então espaçar
    cobre medições diferentes, enquanto pegar as N primeiras leria só a primeira medição."""
    if len(fotos) <= teto:
        return set(range(len(fotos)))
    passo = len(fotos) / teto
    return {min(len(fotos) - 1, int(i * passo)) for i in range(teto)}


def avaliar_fotos(dir_processo, *, objeto: str = "", descrever=None, outros_processos=(),
                  max_descricoes: int = 12) -> dict:
    """Veredito RESOLVIDO das fotos de um processo: reciclagem (objetivo, offline) + coerência com o
    objeto (leitura visual injetada). `descrever`: callable(caminho)->str; None ⇒ só a camada objetiva.

    `max_descricoes` limita a leitura visual. Não é economia decorativa: há processo no acervo com
    **570 e com 1.281** arquivos em `fotos/`, e uma chamada por arquivo não termina nem cabe em cota
    nenhuma. Acima do teto a leitura vira AMOSTRA espaçada — e o resultado **declara** isso em
    `leitura_visual`, porque conclusão tirada de amostra apresentada como se fosse do todo é a
    mentira mais fácil de cometer aqui."""
    d = Path(dir_processo)
    fotos = _fotos_do_processo(d)
    rec = reciclagem([d, *outros_processos]) if outros_processos else reciclagem([d])
    ler = _amostra_para_ler(fotos, max_descricoes) if descrever is not None else set()
    descricoes = []
    for i, f in enumerate(fotos):
        item = {"arquivo": str(f), "exif": exif_resumo(f), "descricao": None}
        if descrever is not None and i in ler:
            try:
                item["descricao"] = descrever(str(f))
            except Exception as e:  # noqa: BLE001 — a leitura visual pode cair; degrada honesto
                logger.debug("VLM falhou (%s): %s", f, e)
                item["erro"] = str(e)[:100]
        descricoes.append(item)
    coer = coerencia_objeto(descricoes, objeto)
    sinais = []
    if rec["grau"] == "vermelho":
        sinais.append({"tipo": "foto_reciclada_entre_processos", "observacao": rec["resumo"]})
    if coer["grau"] in ("amarelo", "vermelho"):
        sinais.append({"tipo": "foto_nao_corresponde_ao_objeto", "observacao": coer["resumo"]})
    ordem = {"nao_aplicavel": 0, "pendente_captura": 0, "pendente_reprocessar": 0,
             "verde": 0, "amarelo": 1, "vermelho": 2}
    grau = max((rec["grau"], coer["grau"]), key=lambda g: ordem.get(g, 0))
    if ordem.get(grau, 0) == 0:                    # nenhuma das camadas acusou: preserva o estado honesto
        grau = rec["grau"] if rec["grau"] != "verde" else ("verde" if coer["grau"] == "verde"
                                                           else coer["grau"])
    lidas = sum(1 for x in descricoes if x.get("descricao"))
    leitura = {"executada": descrever is not None, "arquivos_no_processo": len(fotos),
               "arquivos_enviados": len(ler), "com_descricao": lidas,
               "amostra": bool(ler) and len(ler) < len(fotos)}
    leitura["observacao"] = (
        "leitura visual não executada — a correspondência com o objeto não foi apurada"
        if descrever is None else
        f"leitura visual por AMOSTRA: {len(ler)} de {len(fotos)} arquivos, espaçados na ordem de "
        f"juntada ({lidas} renderam descrição; os demais eram papel ou o provedor não respondeu). "
        "A conclusão sobre correspondência vale para a amostra, não para o processo inteiro."
        if leitura["amostra"] else
        f"leitura visual em TODOS os {len(fotos)} arquivos ({lidas} eram fotografia).")
    return {"grau": grau, "n_fotos": len(fotos), "reciclagem": rec, "coerencia_objeto": coer,
            "sinais": sinais, "fotos": descricoes, "leitura_visual": leitura,
            "resumo": " ".join(s["observacao"] for s in sinais) or rec["resumo"],
            "ressalva": _RESSALVA, "fonte": "foto_medicao"}


# ── a MESMA foto em MEDIÇÕES DIFERENTES do mesmo contrato ─────────────────────────────────────────────────────
# `reciclagem` ignora repetição dentro do processo ("anexo duplicado") — mas num contrato medido MÊS A MÊS, a mesma
# foto no relatório de dois períodos "prova" dois meses de serviço com o registro de um. Caso que ensinou (27/09/2026,
# INEA 35/2023, Geo Ambiental, SEI-070002/005897/2024): a foto de um trator em "Casimiro de Abreu – bota fora" da 14ª
# e 15ª medições (set–nov/2024) reaparece na 28ª e 29ª (out/2025) como "Casimiro de Abreu – Rio Lontra".
# Falso positivo que o corte de MAPA resolve: a imagem de satélite de localização (Google Earth, com pino) repete-se
# legitimamente em todo relatório. Foto de campo tem CÉU (faixa superior lisa): razão entre o desvio do topo e o do
# resto medida em 0,23–0,53 nas fotos e 0,94–1,40 nos mapas. Custo declarado: foto de campo SEM céu fica de fora.
RAZAO_TEXTURA_MAPA = 0.85
_RX_MEDICAO = re.compile(r"(\d{1,3})\s*[ªa°º]\s*medi", re.I)


def _sub_fotos(im) -> list:
    """Uma FAIXA de 2–3 fotos lado a lado (o recorte de `_regioes_foto` pega a linha inteira) separada por colunas
    brancas → as fotos individuais. 18/11/2026: na faixa, as colunas brancas entre as fotos tornam o topo "texturizado"
    e `parece_mapa` dizia "sem céu" para fotos de campo com céu — 6 de 8 grupos 'sem céu' sorteados no acervo eram
    faixas de fotos de obra. Devolve [im] quando não há separação."""
    import numpy as np
    g = np.asarray(im.convert("L").resize((min(im.size[0], 600), 120)), dtype=np.int16)
    branca = (g > 235).mean(axis=0) > 0.9                      # coluna quase toda branca = vão entre fotos
    w = g.shape[1]
    trechos, ini = [], None
    for x, b in enumerate(list(branca) + [True]):
        if not b and ini is None:
            ini = x
        elif b and ini is not None:
            if x - ini >= 0.15 * w:
                trechos.append((ini, x))
            ini = None
    if len(trechos) < 2:
        return [im]
    k = im.size[0] / w
    return [im.crop((round(a * k), 0, round(b * k), im.size[1])) for a, b in trechos]


def parece_mapa(im) -> bool:
    """Imagem SEM céu = mapa de satélite (ou foto sem céu, que fica de fora — custo declarado).

    Faixa com várias fotos: decide foto a foto (`_sub_fotos`) — só é "mapa" se TODAS forem.

    Céu = faixa superior CLARA (brilho ≥ 140) ou AZUL (azul − verde ≥ 40), e LISA (textura do topo < 0,85 da do
    resto). Medido na Geo Ambiental: fotos de campo com topo 177–196 de brilho ou azul − verde 46–88; mapas 40–94 e ≤ 26."""
    subs = _sub_fotos(im)
    if len(subs) > 1:
        return all(_parece_mapa_uma(s) for s in subs)
    return _parece_mapa_uma(im)


def _parece_mapa_uma(im) -> bool:
    from PIL import ImageStat
    rgb = im.convert("RGB")
    w, h = rgb.size
    corte = max(1, h // 6)
    topo_rgb = rgb.crop((0, 0, w, corte))
    r, g_, b = ImageStat.Stat(topo_rgb).mean
    cinza = rgb.convert("L")
    topo = ImageStat.Stat(cinza.crop((0, 0, w, corte)))
    resto = ImageStat.Stat(cinza.crop((0, corte, w, h))).stddev[0] or 1.0
    tem_ceu = (topo.mean[0] >= 140 or (b - g_) >= 40) and topo.stddev[0] / resto < RAZAO_TEXTURA_MAPA
    return not tem_ceu


def reciclagem_entre_medicoes(dir_processo) -> dict:
    """Grupos de foto repetida em relatórios fotográficos de MEDIÇÕES diferentes (período diferente) do processo."""
    import json
    from PIL import Image
    d = Path(dir_processo)
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return {"grau": "nao_aplicavel", "grupos": [], "n_fotos": 0}
    titulos = {int(x["i"]): str(x.get("titulo") or "") for x in man.get("docs") or []
               if isinstance(x, dict) and str(x.get("i", "")).isdigit()}
    idx: dict[int, list[dict]] = {}
    n = 0
    for f in sorted((d / "fotos").glob("*")) if (d / "fotos").is_dir() else []:
        m = re.match(r"(\d+)_", f.name)
        t = titulos.get(int(m.group(1)), "") if m else ""
        med = _RX_MEDICAO.search(t) if re.search(r"fotogr", t, re.I) else None
        if not med:
            continue
        try:
            with Image.open(f) as im:
                im.load()
                for a in [im.crop(c) for c in _regioes_foto(im)] or [im]:
                    h = _hashear(a)
                    if h is None or parece_mapa(a):
                        continue
                    idx.setdefault(h, []).append({"processo": f"medicao {int(med.group(1))}", "arquivo": str(f),
                                                  "medicao": int(med.group(1)), "documento": t})
                    n += 1
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    grupos, usado = [], set()
    baldes: dict = {}
    for h in idx:
        for p in range(8):
            baldes.setdefault((p, (h >> (p * 8)) & 0xFF), []).append(h)
    for h in idx:
        if h in usado:
            continue
        bloco = {h} | {c for p in range(8) for c in baldes.get((p, (h >> (p * 8)) & 0xFF), ())
                       if c not in usado and distancia(h, c) <= LIMIAR_IGUAL}
        usado |= bloco
        oc = [{**o, "_h": hh} for hh in bloco for o in idx[hh]]
        if len({o["medicao"] for o in oc}) < 2:
            continue
        conf = _confirmar_grupo(oc)
        meds = sorted({o["medicao"] for o in conf})
        if len(meds) >= 2:
            grupos.append({"medicoes": meds, "ocorrencias": [{k: v for k, v in o.items() if k != "_h"} for o in conf]})
    grupos.sort(key=lambda g: -(g["medicoes"][-1] - g["medicoes"][0]))
    return {"grau": "vermelho" if grupos else ("verde" if n else "nao_aplicavel"), "grupos": grupos, "n_fotos": n,
            "resumo": (f"{len(grupos)} foto(s) repetida(s) em medições de PERÍODOS diferentes (maior distância: "
                       f"{grupos[0]['medicoes'][0]}ª → {grupos[0]['medicoes'][-1]}ª)" if grupos else
                       f"{n} foto(s) de campo em relatórios de medição, nenhuma repetida entre períodos"),
            "ressalva": ("mapa de satélite fora do confronto (repete legitimamente); foto de campo sem céu também sai "
                         "— ausência de achado não cobre essas. Indício a conferir nas páginas, não prova."),
            "fonte": "foto_medicao.reciclagem_entre_medicoes (dHash + 2ª assinatura, offline)"}
