"""Fonte ÚNICA de leitura da coleta bruta (compliance.db) para os estágios que rodam fora da VM-1 (26/11/2026).

Antes: 5 estágios (E6, E9, E10, E11, E16) tinham cada um o caminho fixo `~/snapshot-20261124/compliance.db` — que só
existe na VM-1, enquanto eles rodam na VM-2/it-campo: toda conferência do E6 registrava «fonte SIAFE ausente». E o
snapshot é o universo CONGELADO da parada de obras: depois da religação o E1 coleta no compliance.db vivo, e quem lê
o snapshot lê dado velho.

Regra:
  · o caminho vem DAQUI (o ENV específico de cada estágio continua valendo, para ensaio/teste);
  · ordem: JFN_FONTE_COLETA → cópia RENOVADA (`~/jfn-fonte-coleta/compliance.db`, distribuída pela VM-1 com md5)
    → snapshot da parada (só enquanto não houver renovada);
  · o nó que tem a fonte anuncia a CAPACIDADE `fonte_coleta`; o estágio que precisa a declara em `recursos` — nó sem
    o arquivo não reserva o job (em vez de rodar e concluir «indisponível»).
CLI: `python -m compliance_agent.fluxo.fonte_coleta distribuir` (VM-1) — cópia consistente pela API de backup do
SQLite, md5, rsync aos nós, md5 remoto e troca atômica.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

CAPACIDADE = "fonte_coleta"
CAPACIDADES = frozenset({CAPACIDADE})       # recurso de PRESENÇA (não é vaga disputada): fora da regra de prioridade
VAGAS = 99
ENV = "JFN_FONTE_COLETA"
PARADA = Path.home() / "snapshot-20261124" / "compliance.db"
RENOVADA = Path.home() / "jfn-fonte-coleta" / "compliance.db"
VIVO = Path.home() / "JFN" / "data" / "compliance.db"
NOS_DESTINO = {"vm2": "vm2-ts", "vm3": "vm3-ts", "itcampo": "it-campo"}     # 01/01/2027: a VM-3 passa a periciar
NO_PRODUTOR = "vm1"          # tem o compliance.db VIVO e gera a cópia; não guarda nem anuncia (disco 86%, 26/11)
VALIDADE_RENOVADA_S = 48 * 3600
# como cada nó recebe dados (stdin) e roda um script: o it-campo é Windows → WSL
_REMOTO = {"vm2": (["ssh", "vm2-ts"], "bash -s", "bash -c"),
           "vm3": (["ssh", "vm3-ts"], "bash -s", "bash -c"),
           "itcampo": (["ssh", "it-campo"], "wsl -d Ubuntu bash -s", "wsl -d Ubuntu -- bash -c")}


def candidatos() -> list[Path]:
    env = os.environ.get(ENV)
    return ([Path(env)] if env else []) + [RENOVADA, PARADA]


def caminho() -> Path:
    """A primeira fonte que existe; se nenhuma, a preferida (o erro do leitor nomeia o que falta)."""
    cs = candidatos()
    return next((p for p in cs if p.is_file()), cs[0])


def disponivel() -> bool:
    return caminho().is_file()


def fresca(p: Path) -> bool:
    """A cópia RENOVADA vale por VALIDADE_RENOVADA_S; o snapshot da parada vale enquanto não houver renovada."""
    if not p.is_file():
        return False
    if p == RENOVADA:
        import time
        return time.time() - p.stat().st_mtime <= VALIDADE_RENOVADA_S
    return True


def capacidades(no: str | None = None) -> dict[str, int]:
    """O que este nó anuncia na reserva: `fonte_coleta` só se a fonte está aqui E fresca. O produtor (VM-1) não
    anuncia. Renovada vencida → não anuncia (o planejador mostra BLOQUEADO) — nunca lê dado velho calado."""
    if (no or os.environ.get("JFN_NO")) == NO_PRODUTOR:
        return {}
    if os.environ.get(ENV):
        return {CAPACIDADE: VAGAS} if Path(os.environ[ENV]).is_file() else {}
    if RENOVADA.exists():
        return {CAPACIDADE: VAGAS} if fresca(RENOVADA) else {}
    return {CAPACIDADE: VAGAS} if PARADA.is_file() else {}


FOLGA_MIN = 4 << 30          # o que sobra no disco do nó depois de escrever a base nova


class _ComMd5:
    """Entrega os bytes do .gz ao descompactador e soma o md5 no caminho (o pacote não passa pelo disco)."""

    def __init__(self, f):
        self.f, self.h = f, hashlib.md5()

    def read(self, n: int = -1) -> bytes:
        b = self.f.read(n)
        self.h.update(b)
        return b


def instalar_gz(gz: Path, md5_esperado: str, destino: Path = RENOVADA) -> str:
    with open(gz, "rb") as f:
        return instalar_fluxo(f, md5_esperado, destino)


def instalar_fluxo(entrada, md5_esperado: str, destino: Path = RENOVADA) -> str:
    """No NÓ: descompacta o .gz que chega, confere o md5 e o tamanho e troca atômica. 'ok' ou o motivo.

    23/12/2026: o quick_check da base inteira saiu DAQUI. O .gz tem o md5 do que a VM-1 gerou, a base passou no quick_check lá
    antes de virar .gz e o gzip confere CRC e tamanho ao abrir: os bytes são os mesmos. Relê-los (9,7 GB, 20 min) esvaziava a
    memória de disco do it-campo e a vazão do texto caía de ~6 mil para ~2,6 mil por hora.
    24/12/2026: a VM-2, que tem o banco do motor, chegou a 0,9 GB livres com o .gz e as duas bases no disco. O .gz deixou de
    ser gravado, e sem folga a cópia nem começa."""
    import gzip
    import shutil
    import zlib
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)                       # resto de uma volta interrompida
    livre = shutil.disk_usage(destino.parent).free
    precisa = (destino.stat().st_size * 21 // 20 if destino.is_file() else 0) + FOLGA_MIN
    if livre < precisa:
        return f"sem espaço ({livre / 1e9:.1f} GB livres, precisa de {precisa / 1e9:.1f}): cópia anterior mantida"
    fonte = _ComMd5(entrada)
    try:
        with gzip.open(fonte, "rb") as f, open(tmp, "wb") as o:
            shutil.copyfileobj(f, o, 1 << 20)
            o.flush()
            os.fsync(o.fileno())
            if hasattr(os, "posix_fadvise"):          # 9,7 GB recém-escritos não expulsam da memória o que os trabalhos usam
                os.posix_fadvise(o.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    except (OSError, EOFError, zlib.error) as exc:    # BadGzipFile é OSError; disco cheio também
        tmp.unlink(missing_ok=True)
        return f"pacote não abriu ({type(exc).__name__}: {str(exc)[:80]}): cópia anterior mantida"
    while fonte.read(1 << 20):
        pass
    if fonte.h.hexdigest() != md5_esperado:
        tmp.unlink(missing_ok=True)
        return f"md5 divergente ({fonte.h.hexdigest()[:12]} ≠ {md5_esperado[:12]}): cópia anterior mantida"
    c = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    try:
        paginas, tam = (c.execute(f"PRAGMA {x}").fetchone()[0] for x in ("page_count", "page_size"))
        tabelas = c.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        chk = "ok" if tabelas and paginas * tam == tmp.stat().st_size else f"tamanho não bate ({paginas} páginas de {tam})"
    except sqlite3.DatabaseError as exc:
        chk = f"base ilegível ({exc})"
    finally:
        c.close()
    for lado in ("-shm", "-wal"):                     # sobras da conferência (base em WAL aberta só para ler)
        Path(str(tmp) + lado).unlink(missing_ok=True)
    if chk != "ok":
        tmp.unlink(missing_ok=True)
        return f"{chk}: cópia anterior mantida"
    os.replace(tmp, destino)
    return "ok"


ENVIOS_MAX = 3
ESPERA_REENVIO_S = 60


def _enviar(arq: Path, cmd: list[str], timeout: int) -> str:
    """9/12/2026: o envio do .gz ao it-campo caía (4, 5 e 8/12; 300 MB passam em 12 s) e a cópia do nó venceu em
    48 h → nó sem `fonte_coleta` e o confirmar_ocr preso na VM-2. Queda de envio = nova tentativa; a última
    falha sobe com rc + cauda do stderr (antes o motivo era cortado antes do rc). Devolve o que o nó respondeu: resposta
    com motivo (md5, espaço) não é queda, e não se repete."""
    for n in range(1, ENVIOS_MAX + 1):
        try:
            with open(arq, "rb") as f:
                r = subprocess.run(cmd, stdin=f, capture_output=True, timeout=timeout)
            resposta = (r.stdout or b"").decode("utf-8", "replace").strip()
            if r.returncode and not resposta:
                raise subprocess.CalledProcessError(r.returncode, cmd, stderr=r.stderr)
            return resposta
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or b"")[-200:].decode("utf-8", "replace").strip()
            if n == ENVIOS_MAX:
                raise OSError(f"envio rc={exc.returncode} após {n} tentativas: {err}") from None
        except subprocess.TimeoutExpired:
            if n == ENVIOS_MAX:
                raise
        time.sleep(ESPERA_REENVIO_S)


def publicar(gz: Path, nos: dict | None = None) -> dict:
    """VM-1, dentro do E17 do backup diário: manda o .gz JÁ conferido (≈1/4 do cru) a cada nó e roda `instalar`
    lá. Nó que falha fica com a cópia anterior e o motivo é devolvido (a cópia vence em 48 h → BLOQUEADO visível)."""
    md5 = _md5(gz)
    out = {"md5": md5, "bytes_gz": gz.stat().st_size, "nos": {}}
    for no, (ssh, sh, shc) in (_REMOTO if nos is None else nos).items():
        try:
            r = _enviar(gz, [*ssh, f"{shc} 'cd ~/JFN-worker && .venv/bin/python -m compliance_agent.fluxo.fonte_coleta "
                                   f"instalar - {md5}'"], 7200)
            out["nos"][no] = (r.splitlines() or ["sem resposta do nó"])[-1]
        except (subprocess.SubprocessError, OSError) as exc:
            out["nos"][no] = f"falhou: {type(exc).__name__}: {str(exc)[:160]}"
            continue
        if out["nos"][no] == "ok":
            out.setdefault("familia", {})[no] = _publicar_familia(ssh, sh, shc)
    return out


def _publicar_familia(ssh: list[str], sh: str, shc: str) -> str:
    """4/12/2026: o mapa de família (só na VM-1) vai DEPOIS da base instalada, em passo próprio — falha aqui nunca
    impede a cópia da base (o E11 declara a família INDISPONÍVEL); nó com código antigo só ignora o comando."""
    if not FAMILIA_JSON.is_file():
        return "sem sei_familia.json na VM-1"
    alvo = "jfn-fonte-coleta/sei_familia.json.tmp"
    try:
        with open(FAMILIA_JSON, "rb") as f:
            subprocess.run([*ssh, f"{shc} 'cat > ~/{alvo}'"], stdin=f, check=True, timeout=1800)
        script = (f"cd ~/JFN-worker && .venv/bin/python -m compliance_agent.fluxo.fonte_coleta instalar_familia "
                  f"~/{alvo} {_md5(FAMILIA_JSON)}; rm -f ~/{alvo}\n")
        r = subprocess.run([*ssh, sh], input=script, capture_output=True, text=True, timeout=1800)
        return (r.stdout.strip().splitlines() or [f"sem saída rc={r.returncode}"])[-1]
    except (subprocess.SubprocessError, OSError) as exc:
        return f"falhou: {type(exc).__name__}: {str(exc)[:160]}"


def instalar_familia(js: Path, md5_esperado: str, destino: Path | None = None) -> str:
    """No NÓ: confere o md5 do JSON e grava `familia.db` (só a tabela `sei_familia`) com troca atômica — a base da
    fonte NUNCA é escrita (os estágios a abrem com immutable=1). 'familia ok: N linhas' ou o motivo."""
    destino = destino or FAMILIA_DB
    if _md5(js) != md5_esperado:
        return "familia: md5 divergente — tabela anterior mantida"
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)
    c = sqlite3.connect(tmp)
    try:
        n = embutir_familia(c, js)
    finally:
        c.close()
    if not n:
        tmp.unlink(missing_ok=True)
        return "familia: JSON sem linhas — tabela anterior mantida"
    os.replace(tmp, destino)
    return f"familia ok: {n} linhas"


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


FAMILIA_JSON = VIVO.parent / "sei_familia.json"      # tools/acervo_regras_e_familia (só na VM-1)
FAMILIA_DB = RENOVADA.parent / "familia.db"          # no nó: arquivo próprio (a base da fonte é só-leitura/imutável)


def embutir_familia(dst: sqlite3.Connection, arq: Path | None = None) -> int:
    """4/12/2026: a perícia (E11, VM-2/it-campo) precisa da FAMÍLIA do processo (quem ele cita e quem o cita) e o
    JSON só existia na VM-1. Vai na cópia distribuída como tabela — mesmo canal, mesmo md5. Sem o JSON: tabela não
    é criada (o leitor declara INDISPONÍVEL). Devolve o nº de linhas."""
    arq = arq or FAMILIA_JSON
    try:
        fam = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    so = lambda x: "".join(ch for ch in str(x) if ch.isdigit())          # noqa: E731
    no_acervo = set(fam.get("no_acervo") or [])
    linhas = [(so(p), o, direcao, int(k), int(o in no_acervo))
              for direcao, chave in (("cita", "cita"), ("citado_por", "citado_por"))
              for p, outros in (fam.get(chave) or {}).items() for o, k in (outros or {}).items()]
    dst.execute("DROP TABLE IF EXISTS sei_familia")
    dst.execute("CREATE TABLE sei_familia(processo_norm TEXT, outro TEXT, direcao TEXT, n_docs INTEGER, "
                "no_acervo INTEGER)")
    dst.executemany("INSERT INTO sei_familia VALUES (?,?,?,?,?)", linhas)
    dst.execute("CREATE INDEX sei_familia_ix ON sei_familia(processo_norm)")
    dst.commit()
    return len(linhas)


def distribuir(origem: Path = VIVO, nos: dict[str, str] | None = None) -> dict:
    """VM-1: cópia consistente do compliance.db vivo (API de backup, sem travar o coletor) → md5 → cada nó recebe em
    .tmp, confere o md5 lá e troca atomicamente. Nó que falha fica com a cópia anterior (registrado, não calado)."""
    RENOVADA.parent.mkdir(parents=True, exist_ok=True)
    tmp = RENOVADA.with_suffix(".db.tmp")
    src = sqlite3.connect(f"file:{origem}?mode=ro", uri=True, timeout=120)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst, pages=4096)
        embutir_familia(dst)
    finally:
        dst.close()
        src.close()
    md5 = _md5(tmp)
    os.replace(tmp, RENOVADA)
    out = {"md5": md5, "bytes": RENOVADA.stat().st_size, "nos": {}}
    for no, host in (NOS_DESTINO if nos is None else nos).items():
        alvo = "jfn-fonte-coleta/compliance.db"
        try:
            subprocess.run(["ssh", host, "mkdir -p ~/jfn-fonte-coleta"], check=True, timeout=60)
            subprocess.run(["nice", "-n", "15", "ionice", "-c3", "rsync", "-a", "--partial", "--inplace",
                            "--timeout=300", str(RENOVADA), f"{host}:{alvo}.tmp"], check=True, timeout=7200)
            r = subprocess.run(["ssh", host, f"md5sum ~/{alvo}.tmp | cut -c1-32"], capture_output=True, text=True,
                               check=True, timeout=1800).stdout.strip()
            if r != md5:
                out["nos"][no] = f"md5 divergente ({r[:12]} ≠ {md5[:12]}): cópia anterior mantida"
                continue
            subprocess.run(["ssh", host, f"mv -f ~/{alvo}.tmp ~/{alvo}"], check=True, timeout=60)
            out["nos"][no] = "ok"
        except (subprocess.SubprocessError, OSError) as exc:
            out["nos"][no] = f"falhou: {type(exc).__name__}: {str(exc)[:160]}"
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["instalar"] and len(argv) == 3:
        r = (instalar_fluxo(sys.stdin.buffer, argv[2]) if argv[1] == "-"
             else instalar_gz(Path(argv[1]).expanduser(), argv[2]))
        print(r)
        return 0 if r == "ok" else 1
    if argv[:1] == ["instalar_familia"] and len(argv) == 3:
        r = instalar_familia(Path(argv[1]).expanduser(), argv[2])
        print(r)
        return 0 if r.startswith("familia ok") else 1
    if argv[:1] == ["publicar"] and len(argv) == 2:
        r = publicar(Path(argv[1]))
        print(f"fonte_coleta: {json.dumps(r, ensure_ascii=False)}")
        return 0 if all(v == "ok" for v in r["nos"].values()) else 1
    if argv[:1] == ["distribuir"]:
        r = distribuir()
        print(f"fonte_coleta: {json.dumps(r, ensure_ascii=False)}")
        return 0 if all(v == "ok" for v in r["nos"].values()) else 1
    print(json.dumps({"caminho": str(caminho()), "disponivel": disponivel(),
                      "candidatos": [str(p) for p in candidatos()]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
