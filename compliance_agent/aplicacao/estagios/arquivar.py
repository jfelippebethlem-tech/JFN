# -*- coding: utf-8 -*-
"""E7 `arquivar` — o ORIGINAL sai da VM pela PORTA ÚNICA, com md5 conferido, índice atualizado e o espaço liberado
medido (plano mestre v2 §3.2 E7, §3.5 "o PDF pendente de OCR nunca sai da VM-2"; item O3.4). Absorve
`sei_arquivo_frio`, `sei_compactar`, `arquivar_*_lane` e `hd_migracao` como DESTINO e REGRAS — o transporte é o de
`compliance_agent/armazenamento` (rclone, política por classe, pré-voo do grátis, índice único), nunca rsync/rclone
avulso (CLAUDE.md, NÃO REINVENTAR 11).

Entrada: `arquivar:<processo>|<doc_id>|<sha16>` — o evento `confirmar_ocr/*` (E6 concluído — 26/11/2026, antes era `ocr/terminado` e corria com o E6) ou `texto/sem_ocr` (E4). Payload
`{processo, doc_id, sha256, arquivo? | rel?, apagar? (padrão sim)}`.

TRAVAS, na ordem (cada uma testada):
  1. NADA QUE O E5 AINDA PRECISA SAI: a versão tem página `escaneada` no E4 e não tem `transformacao` `ocr` ⇒
     `OcrPendente` (espera conhecida: `Adiado`, volta em 1 h sem gastar tentativa; o PDF fica quente na VM-2). Também a fila LEGADA de OCR
     (`data/sei_ocr_gpu_fila.txt` e o que a reserva tem reservado), enquanto ela existir;
  2. o arquivo É a versão: sha256 recalculado = o da versão (senão ErroPermanente — outro arquivo no lugar);
  3. GUARDAR pela porta única (`Destino.guardar`, classe `sei_pdf` = re-obtível, 1 cópia no Drive);
  4. APAGAR SÓ DEPOIS DO HASH: a cópia conferida no índice (`Destino.conferir`: unidade com o md5 local e todas as
     vagas da política com cópia `ok`) E o md5 do arquivo RELIDO imediatamente antes de apagar = o mesmo. Qualquer
     um falhando ⇒ o arquivo fica e o efeito falha. `apagar=False` ⇒ só guarda. ORDEM: `arquivamento` apagado=false
     → unlink → `registrar_apagado` → UPDATE apagado=true; a retomada termina o apagado=false cujo arquivo já sumiu
     (só com a cópia conferida pela porta única).
Sem destino (rede, cota do grátis): erro transitório ⇒ fica quente na VM-2 até a nuvem voltar (§3.2 "sem o it-campo").
O ÍNDICE do HD externo (`tools/hd_indice --publicar`, com o 00-LEIAME, regra do dono de 23/11) é o passo `indice`
da rotina, depois do lote: a porta única já indexa cada arquivo no `data/armazenamento_indice.db`.

Saída (PG): `arquivamento` (sha256, md5, bytes, destino, chave no índice, cópias, apagado). Idempotente pela PK
(processo, doc_id, sha256, destino): repetir não duplica e o arquivo já apagado com cópia conferida é `ja_arquivado`.
Efeito conferido (outro processo): a linha existe; o índice da porta única confirma a cópia com o md5 gravado;
apagado ⇔ o arquivo não está mais no disco; não apagado ⇒ o arquivo segue com o mesmo md5.

CLI:
    python -m compliance_agent.aplicacao.estagios.arquivar indice        # tools.hd_indice --publicar (LEIAME)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Protocol

from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, Estagio
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo.fila import Adiado, Resultado

VERSAO = "e7-1"
CLASSE = "sei_pdf"
FILA_OCR_LEGADA = A.RAIZ / "data" / "sei_ocr_gpu_fila.txt"


OCR_PENDENTE_REABRE_S = 3600


class OcrPendente(Adiado):
    """O OCR desta versão ainda não terminou: o original não sai da VM-2 (o job tenta de novo depois).
    5/12/2026: era RuntimeError e gastava as tentativas — 90 jobs na quarentena só por esperar o OCR (fila de ~11 mil).
    Esperar o produtor é `Adiado`: volta em 1 h sem gastar tentativa."""

    def __init__(self, motivo: str):
        import datetime as _dt
        super().__init__(motivo, reabre_em=_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=OCR_PENDENTE_REABRE_S))


def md5_arquivo(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ── destino (porta única; injetável) ───────────────────────────────────────────────────────────────────────────
class Destino(Protocol):
    nome: str

    def guardar(self, arquivo: Path) -> dict: ...            # {chave, md5, copias: {remoto: status}}

    def conferir(self, chave: str, md5: str) -> bool: ...

    def registrar_apagado(self, chave: str, arquivo: Path) -> None: ...


class PortaUnica:
    """`compliance_agent.armazenamento`: `guardar` (sobe + confere + indexa, SEM apagar — quem apaga é o E7, depois
    da própria conferência) e o índice para conferir e registrar o apagado (journal + `membros.local_apagado_em`)."""
    nome = "porta_unica"

    def guardar(self, arquivo: Path) -> dict:
        from compliance_agent import armazenamento as AR
        try:
            r = AR.guardar(arquivo, CLASSE, apagar_local=False)
        except AR.ErroArmazenamento as e:
            raise RuntimeError(f"porta única recusou {arquivo.name}: {e} — fica quente até a nuvem voltar") from e
        con = AR.conectar()
        try:
            u = con.execute("SELECT md5 FROM unidades WHERE chave = ?", (r["chave"],)).fetchone()
        finally:
            con.close()
        return {"chave": r["chave"], "md5": u["md5"] if u else None, "copias": r["copias"]}

    def conferir(self, chave: str, md5: str) -> bool:
        """No índice deste nó e nas cópias dos índices dos outros (5/12/2026: a VM-2 arquivou e apagou, o it-campo
        conferia só no dele e o job voltava em laço — 134 `arquivar` com «copia_no_indice: false»)."""
        from compliance_agent import armazenamento as AR
        for db in AR.indices_para(chaves=[chave]):
            con = AR.conectar(db)
            try:
                u = con.execute("SELECT md5, natureza FROM unidades WHERE chave = ?", (chave,)).fetchone()
                oks = {c["destino"] for c in con.execute(
                    "SELECT destino FROM copias WHERE chave = ? AND status = 'ok'", (chave,))}
                # original dentro de um pacote (26/12/2026): o md5 é o do membro, não o do tar
                dele = u is not None and (u["md5"] == md5 or con.execute(
                    "SELECT 1 FROM membros WHERE chave = ? AND md5 = ? LIMIT 1", (chave, md5)).fetchone() is not None)
            finally:
                con.close()
            if dele and copia_basta(u["natureza"], oks):
                return True
        return False

    def registrar_apagado(self, chave: str, arquivo: Path) -> None:
        from compliance_agent import armazenamento as AR
        con = AR.conectar()
        try:
            AR.journal(con, "apagar_local", str(arquivo), "E7 arquivar: cópia conferida por md5", f"e7-{chave}")
            con.execute("UPDATE membros SET local_apagado_em = ? WHERE chave = ? AND (nome = '' OR caminho = ?)",
                        (AR.agora(), chave, str(arquivo)))
            con.commit()
        finally:
            con.close()


def copia_basta(natureza: str, oks: set[str]) -> bool:
    """A conferência DEPOIS de arquivar: o re-obtível guardado está seguro com UMA cópia conferida em qualquer remoto.
    4/12/2026: comparar com a política de HOJE reprovava o que foi guardado sob a de ontem — o re-obtível passou do Drive
    ao HD2 e 102 `arquivar` (Drive conferido, md5 certo) ficaram em falhou_efeito com «copia_no_indice: false». O
    insubstituível segue exigindo todas as vagas da política vigente. Puro (fora `AR.vagas_satisfeitas`)."""
    from compliance_agent import armazenamento as AR
    return AR.vagas_satisfeitas(natureza, oks) or (natureza == "reobtivel" and bool(oks))


def obter_destino() -> Destino:
    return PortaUnica()


# ── travas ─────────────────────────────────────────────────────────────────────────────────────────────────────
def fila_ocr_legada() -> set[str]:
    """`integra_<tag>/NNN.pdf` que o OCR legado ainda vai ler: a fila da GPU e o que a reserva tem reservado."""
    out = set()
    if FILA_OCR_LEGADA.is_file():
        out |= {ln.strip() for ln in FILA_OCR_LEGADA.read_text(encoding="utf-8").splitlines() if ln.strip()}
    from tools.sei_ocr_reserva import reservados_pela_reserva
    return out | set(reservados_pela_reserva())


def ocr_pendente(con, processo: str, doc_id: str, sha: str, rel: str | None, raiz: Path | None,
                 legada: set[str]) -> str | None:
    """Motivo se o E5 ainda precisa deste original; None se pode sair."""
    if rel:                                  # item legado: o OCR dele é o da fila legada (GPU/reserva)
        return "na fila legada de OCR (GPU/reserva)" if rel in legada else None
    lat = T.ler_lateral(T.caminho_lateral(processo, doc_id, sha, "e4", raiz))
    if lat is None:
        return "sem texto do E4 (não sei se há página escaneada)"
    escaneadas = lat[0].get("escaneadas")
    if escaneadas and T.transformacao_de(con, processo, doc_id, O.TIPO_TRANSFORMACAO, sha) is None:
        return f"{len(escaneadas)} página(s) escaneada(s) sem OCR terminado"
    return None


def localizar(con, processo: str, doc_id: str, sha: str, payload: dict) -> Path | None:
    """O original local (sem baixar do frio: o que já saiu não é para trazer de volta)."""
    if payload.get("rel"):
        # 4/12/2026: a 1ª raiz pode ter a RECAPTURA (outra versão) e a do job estar no frio — cópia com sha errado é
        # pulada, como no `ocr.localizar_pdf` (5 de 5 na quarentena tinham a versão certa na raiz seguinte)
        for raiz in O.raizes_legado():
            p = raiz / str(payload["rel"])
            if p.is_file() and (not sha or T.sha256_arquivo(p) == sha):     # sem sha (fila_gpu): a 1ª cópia
                return p
        return None
    try:
        p = T.localizar_binario(con, processo, doc_id, sha, payload.get("arquivo"))
    except RuntimeError:
        return None
    # 5/12/2026: a cópia que a porta trouxe para o cache (`obter`, para o OCR) NÃO é o original — ele já foi arquivado;
    # arquivá-la de novo duplicava a unidade e o job entrava em laço
    from compliance_agent import armazenamento as AR
    frio = AR.cache_frio().resolve()
    if p is None or frio not in Path(p).resolve().parents:
        return p
    # 24/12/2026: o índice devolve a 1ª cópia do nó; se é a do cache, o original pode estar ao lado — 53 reprovados com ele
    # no disco («sem_original_local: false»)
    aqui = BO.no_atual()
    return next((Path(cam) for no, cam in BO.copias(con, sha) if no == aqui and frio not in Path(cam).resolve().parents
                 and Path(cam).is_file() and T.sha256_arquivo(Path(cam)) == sha), None)


def na_porta_legado(rel: str, bancos: list | None = None) -> dict | None:
    """Item da fila legada (`rel`) já guardado na porta por QUALQUER nó: o índice local e os sincronizados das outras
    máquinas (`armazenamento.bancos()`), com cópia conferida (status ok). None se nenhum índice tem.

    8/12/2026: 121 jobs do E7 iam à quarentena «original não está no disco e não há arquivamento» — o zelador da VM-2
    tinha guardado o PDF (índice vm2.db, hd2 ok), o OCR do it-campo leu da porta e o evento do OCR criou o E7, que só
    olhava o disco e o PG. Casa pelo sufixo `/<rel>` (integra_<tag>/NNN.pdf), o mesmo nome em qualquer raiz."""
    if bancos is None:
        from compliance_agent import armazenamento as AR
        bancos = AR.indices_para([p for p in [AR.processo_de(rel)] if p])
    for db in bancos:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
        try:
            r = con.execute("SELECT m.chave, m.caminho, m.md5 FROM membros m JOIN copias c ON c.chave = m.chave "
                            "WHERE m.caminho LIKE ? AND c.status = 'ok' LIMIT 1", ("%/" + rel,)).fetchone()
        finally:
            con.close()
        if r:
            return {"chave": r[0], "caminho": r[1], "md5": r[2], "indice": Path(db).name}
    return None


def copia_no_cache(con, sha: str) -> Path | None:
    """A cópia íntegra (sha conferido) que o cache da porta tem NESTE nó. Não é o original, mas prova o conteúdo."""
    return next((Path(c) for _, c in BO.copias(con, sha) if "/jfn-frio/" in str(c) and Path(c).is_file()
                 and T.sha256_arquivo(Path(c)) == sha), None)


def o_mesmo_conteudo(membros: list[tuple[dict, int | None]], bytes_: int | None) -> dict | None:
    """Do que a guarda tem num caminho, o que é o original procurado. 01/01/2027: `030.pdf` é outro documento em cada captura (13.825
    caminhos com mais de um conteúdo), e o job fechava com o primeiro que aparecesse. Vale um conteúdo só, do mesmo tamanho."""
    iguais = [m for m, n in membros if None in (n, bytes_) or n == bytes_]
    return iguais[0] if len({m["md5"] for m in iguais}) == 1 else None


def na_porta_pelo_indice(con, sha: str, bancos: list | None = None, md5: str | None = None) -> dict | None:
    """Original que o zelador já guardou em LOTE (tar), com cópia conferida: casa o caminho exato que `binario_onde`
    registrou para este sha. 23/12/2026: de 200 presos «não está no disco», 189 estavam assim — o E7 só conhecia o PG.
    24/12/2026: quando só resta a cópia do cache, casa pelo md5 do conteúdo (o nome em `conteudo/<md5>.pdf`, ou o do
    arquivo conferido aqui): 106 de 128 presos já estavam guardados, em pacote de outra pasta.
    `md5` conhecido: só ele vale (o nome `688.pdf` é outro documento em cada captura)."""
    todos = [str(c) for _, c in BO.copias(con, sha)]
    caminhos = [c for c in todos if "/jfn-frio/" not in c]
    md5s = {Path(c).stem for c in todos if "/jfn-frio/conteudo/" in c}
    if (cache := copia_no_cache(con, sha)) is not None:
        md5s.add(md5_arquivo(cache))
    if md5:
        caminhos, md5s = [], {md5}
    if not caminhos and not md5s:
        return None
    if bancos is None:
        from compliance_agent import armazenamento as AR
        bancos = AR.indices_para({p for p in map(AR.processo_de, caminhos) if p}, md5s=md5s)
    marcas, marcas5 = ",".join("?" * len(caminhos)), ",".join("?" * len(md5s))
    tamanhos = BO.tamanhos(con, sha) if caminhos else {}
    nos_caminhos: dict[str, list] = {c: [] for c in caminhos}
    for db in bancos:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
        try:
            achados = c.execute(f"SELECT m.chave, m.caminho, m.md5, m.bytes FROM membros m JOIN copias c ON c.chave = m.chave "
                                f"WHERE (m.caminho IN ({marcas}) OR m.md5 IN ({marcas5})) AND c.status = 'ok'",
                                [*caminhos, *md5s]).fetchall()
        finally:
            c.close()
        for chave, cam, m5, n in achados:
            m = {"chave": chave, "caminho": cam, "md5": m5, "indice": Path(db).name}
            if m5 in md5s:
                return m
            nos_caminhos[cam].append((m, n))
    return next((m for cam, ms in nos_caminhos.items() if (m := o_mesmo_conteudo(ms, tamanhos.get(cam)))), None)


def no_do_original(con, processo: str, doc_id: str, sha: str, payload: dict, aqui: str) -> str | None:
    """O OUTRO nó da lista do job que guarda o original, ou None (5/12/2026).

    O E7 roda em mais de um nó e quem reserva primeiro pode não ter o arquivo: em 5/12, 254 jobs foram à quarentena
    («não está no disco») com os 177 originais no it-campo. Versão com aquisição registrada: o nó da aquisição. Item da
    fila legada (`rel`) sem aquisição: o it-campo, único com os HDs (D:/F:) de `ocr.raizes_legado`. Nunca devolve o
    próprio nó — quem foi apontado e também não acha cai no erro normal (sem pingue-pongue)."""
    outros = [n for n in (payload.get("nos") or []) if n != aqui]
    if not outros:
        return None
    r = None
    if sha:
        r = con.execute("SELECT a.no FROM versoes v JOIN aquisicao a ON a.id = v.aquisicao_id WHERE v.processo = %s "
                        "AND v.doc_id = %s AND v.sha256 = %s AND v.hash_de = 'binario' AND a.no IS NOT NULL LIMIT 1",
                        (processo, doc_id, sha)).fetchone()
        if r is not None and r[0] in outros:
            return r[0]
        # 23/12/2026: 2.120 na quarentena em 18 min com o PDF no it-campo — quem capturou foi a VM-3 (fora da lista) e a
        # espera desistia aí. O índice por sha diz onde ele está HOJE; se diz que está AQUI e não está, o índice é que está
        # velho: erro normal, sem pingue-pongue
        # A cópia do cache da porta não é o original (`localizar` a recusa): contá-la mandava a vez a quem não o tem, e
        # 1.601 originais que só a VM-3 guardava voltaram à quarentena
        onde = {n for n, cam in BO.copias(con, sha) if "/jfn-frio/" not in str(cam)}
        if aqui not in onde:
            outro = next((n for n in outros if n in onde), None)
            if outro:
                return outro
    if r is None and payload.get("rel") and "itcampo" in outros:
        return "itcampo"
    return None


# ── PG ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def registro(con, processo: str, doc_id: str, sha: str, destino: str) -> dict | None:
    r = con.execute("SELECT md5, bytes, chave, copias, origem, apagado FROM arquivamento WHERE processo = %s AND "
                    "doc_id = %s AND sha256 = %s AND destino = %s", (processo, doc_id, sha, destino)).fetchone()
    return None if r is None else dict(zip(("md5", "bytes", "chave", "copias", "origem", "apagado"), r))


INS_ARQUIVAMENTO = (
    "INSERT INTO arquivamento(processo, doc_id, sha256, md5, bytes, destino, chave, copias, origem, apagado, job_chave, ficha) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT ON CONSTRAINT arquivamento_pk DO UPDATE SET md5 = excluded.md5, "
    "copias = excluded.copias, apagado = arquivamento.apagado OR excluded.apagado, job_chave = excluded.job_chave, "
    "ficha = excluded.ficha, em = now()")


def marcar_apagado(con, processo: str, doc_id: str, sha: str, destino: str) -> None:
    con.execute("UPDATE arquivamento SET apagado = true, em = now() WHERE processo = %s AND doc_id = %s AND "
                "sha256 = %s AND destino = %s", (processo, doc_id, sha, destino))


def ja_guardado_sem_original(con, processo: str, doc_id: str, sha: str, payload: dict, no: str, destino: str) -> dict | None:
    """O índice da porta já tem o conteúdo e nenhum nó tem o original: fecha sem procurar. 26/12/2026: `localizar` trazia do
    pacote para o cache o PDF e todos os vizinhos do processo, só para recusá-los («é cópia do cache») e fechar assim mesmo."""
    if not sha or payload.get("rel") or payload.get("arquivo") or registro(con, processo, doc_id, sha, destino) is not None:
        return None
    # 29/12/2026: a cópia do cache da porta não é o original; contada como tal, metade dos já guardados seguia pelo caminho longo
    if any("/jfn-frio/" not in str(cam) and Path(cam).is_file() for _, cam in BO.copias(con, sha)) \
            or (BO.cache_local(A.RAIZ) / f"{sha}.pdf").is_file():
        return None
    if no_do_original(con, processo, doc_id, sha, payload, no):
        return None
    porta = na_porta_pelo_indice(con, sha)
    return None if porta and original_de_volta(porta, sha) else porta


def original_de_volta(porta: dict, sha: str) -> bool:
    """O mesmo conteúdo ainda no lugar de onde foi guardado, sem registro no índice por sha: há o que apagar."""
    p = Path(porta["caminho"])
    return "/jfn-frio/" not in str(p) and p.is_file() and T.sha256_arquivo(p) == sha


def _handler(payload: dict, ctx: Contexto) -> Resultado:
    """Índice da nuvem ocupado por outra gravação é espera, não falha do documento. 1º/01/2027: 178 documentos em 24 h gastaram
    tentativa com «database is locked»; quem segura o índice por mais de 60 s não foi apurado."""
    try:
        return _arquivar(payload, ctx)
    except sqlite3.OperationalError as e:
        if "database is locked" not in str(e):
            raise
        raise Adiado(f"índice da nuvem ocupado por outra gravação em {ctx.no}") from e


def _arquivar(payload: dict, ctx: Contexto) -> Resultado:
    processo, doc_id, sha = T.alvo_do(payload, ctx)
    raiz = Path(payload["raiz_texto"]) if payload.get("raiz_texto") else None
    apagar = payload.get("apagar", True) is not False
    destino = obter_destino()
    con = T.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        if (np_ := ja_guardado_sem_original(con, processo, doc_id, sha, payload, ctx.no, destino.nome)) is not None:
            ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "ja_na_porta": True, "porta": np_,
                  "liberado_bytes": 0, "versao": VERSAO}
            return Resultado(efeito=ef, eventos=[])
        pdf = localizar(con, processo, doc_id, sha, payload)
        sha = sha or (T.sha256_arquivo(pdf) if pdf is not None else "")     # item legado: o arquivo achado
        ja = registro(con, processo, doc_id, sha, destino.nome) if sha else None
        if pdf is None:
            if ja and not ja["apagado"]:                     # retomada: caiu entre o unlink e o UPDATE (1.4)
                if not destino.conferir(ja["chave"], ja["md5"]):
                    # 26/12/2026: 070002/005877/2024 ficou preso com o mesmo conteúdo guardado num pacote da VM-2
                    if (np_ := na_porta_pelo_indice(con, sha, md5=ja["md5"])) is not None:
                        ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "ja_na_porta": True, "porta": np_,
                              "liberado_bytes": 0, "versao": VERSAO}
                        return Resultado(efeito=ef, eventos=[])
                    raise RuntimeError(f"{processo} {doc_id}: original {sha[:12]} sumiu do disco e a cópia "
                                       f"{ja['chave']} não confere na porta única — arquivamento fica apagado=false")
                destino.registrar_apagado(ja["chave"], Path(ja["origem"]))
                marcar_apagado(con, processo, doc_id, sha, destino.nome)
                ja["apagado"] = True
            if ja and ja["apagado"]:                         # idempotente: já saiu com cópia conferida
                dono = ja["chave"].split("/", 1)[0]
                if dono != ctx.no and not destino.conferir(ja["chave"], ja["md5"]):
                    # 11/12/2026: a cópia do índice de `dono` aqui está velha — conferir daqui reprovava sem perda
                    raise Adiado(f"{processo} {doc_id}: cópia {ja['chave']} está no índice de {dono}, que aqui "
                                 f"não confere — espera {dono} reservar", no=dono)
                ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "destino": destino.nome, **ja,
                      "ja_arquivado": True, "liberado_bytes": 0, "versao": VERSAO}
                return Resultado(efeito=ef, eventos=[])
            if payload.get("rel") and not ja:               # legado já guardado por outro nó (8/12/2026)
                np_ = na_porta_legado(str(payload["rel"]))
                if np_:
                    ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "rel": str(payload["rel"]),
                          "ja_na_porta": True, "porta": np_, "liberado_bytes": 0, "versao": VERSAO}
                    return Resultado(efeito=ef, eventos=[])
            outro = no_do_original(con, processo, doc_id, sha, payload, ctx.no)
            if outro:
                raise Adiado(f"{processo} {doc_id}: original {sha[:12]} está no nó {outro}, não em {ctx.no} — "
                             f"espera o nó certo reservar", no=outro)
            np_ = na_porta_pelo_indice(con, sha) if sha and not ja else None
            if np_:                                          # já saiu do disco pelo zelador, com cópia conferida
                ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "ja_na_porta": True, "porta": np_,
                      "liberado_bytes": 0, "versao": VERSAO}
                return Resultado(efeito=ef, eventos=[])
            # nenhum índice tem o conteúdo: a cópia íntegra do cache é a última que existe — guarda-se ela (24/12/2026)
            pdf = copia_no_cache(con, sha) if sha and not ja else None
            if pdf is None:
                no = next((n for n, cam in BO.copias(con, sha) if n != ctx.no and n in (payload.get("nos") or [])
                           and "/jfn-frio/" in str(cam)), None) if sha and not ja else None
                if no and not any(n == ctx.no for n, _ in BO.copias(con, sha)):
                    raise Adiado(f"{processo} {doc_id}: só resta a cópia do cache de {no} — espera ele reservar")
                raise RuntimeError(f"{processo} {doc_id}: original {sha[:12]} não está no disco e não há arquivamento")
        motivo = ocr_pendente(con, processo, doc_id, sha, payload.get("rel"), raiz, obter_fila_legada())
        if motivo:
            raise OcrPendente(f"{processo} {doc_id}: {motivo} — o original fica na VM-2")
        if T.sha256_arquivo(pdf) != sha:
            raise ErroPermanente(f"{processo} {doc_id}: {pdf.name} não é a versão {sha[:12]}")
        md5, nbytes = md5_arquivo(pdf), pdf.stat().st_size
        g = destino.guardar(pdf)
        conferido = g.get("md5") == md5 and destino.conferir(g["chave"], md5)
        apagado = False
        if conferido:                       # o registro (apagado=false) vem ANTES do unlink: INSERT que falha ⇒ fica
            with con.transaction():
                con.execute(INS_ARQUIVAMENTO,
                            (processo, doc_id, sha, md5, nbytes, destino.nome, g["chave"],
                             json.dumps(g.get("copias") or {}), str(pdf), False, ctx.chave, ctx.ficha))
            if apagar and md5_arquivo(pdf) == md5:                       # relido IMEDIATAMENTE antes de apagar
                pdf.unlink()
                destino.registrar_apagado(g["chave"], pdf)
                marcar_apagado(con, processo, doc_id, sha, destino.nome)
                apagado = True
    finally:
        con.close()
    ef = {"processo": processo, "doc_id": doc_id, "sha256": sha, "destino": destino.nome, "md5": md5, "bytes": nbytes,
          "chave": g["chave"], "copias": g.get("copias"), "origem": str(pdf), "conferido": conferido,
          "apagado": apagado, "pedido_apagar": apagar, "liberado_bytes": nbytes if apagado else 0,
          "ja_arquivado": False, "versao": VERSAO, "em": time.strftime("%Y-%m-%d %H:%M:%S")}
    ev = [{"fonte": "arquivar", "tipo": "arquivado", "chave": f"{processo}|{doc_id}",
           "detalhe": {"sha256": sha, "apagado": apagado, "liberado_bytes": ef["liberado_bytes"]}}] if conferido else []
    return Resultado(efeito=ef, eventos=ev)


def obter_fila_legada() -> set[str]:
    return fila_ocr_legada()


def conferir(con, ef: dict) -> dict:
    if ef.get("ja_na_porta"):                    # legado guardado por outro nó: nada a liberar aqui
        if not ef.get("rel"):                    # achado pelo sha: o índice ainda o confirma e aqui não há original
            # 24/12/2026: o mesmo PDF na pasta de OUTRO processo tem arquivamento próprio (60 reprovados sem perda), e nome
            # reaproveitado pela recaptura não é o original: conta só a pasta deste processo, com o conteúdo conferido
            pasta = f"integra_{ef['processo'].replace('/', '_')}"
            aqui = [Path(cam) for _, cam in BO.copias(con, ef["sha256"]) if "/jfn-frio/" not in str(cam)
                    and any(x == pasta or x.startswith(pasta + "__") for x in Path(cam).parts)]
            c = {"copia_na_porta": na_porta_pelo_indice(con, ef["sha256"]) is not None,
                 "sem_original_local": not any(x.is_file() and T.sha256_arquivo(x) == ef["sha256"] for x in aqui)}
            c["ok"] = all(c.values())
            return c
        c = {"copia_na_porta": na_porta_legado(ef["rel"]) is not None,
             # 26/12/2026: no lugar pode haver a RECAPTURA, com outro conteúdo (o `localizar` a pula pelo sha): não é o original
             "sem_original_local": not any(p.is_file() and (not ef.get("sha256") or T.sha256_arquivo(p) == ef["sha256"])
                                           for p in (r / ef["rel"] for r in O.raizes_legado()))}
        c["ok"] = all(c.values())
        return c
    r = registro(con, ef["processo"], ef["doc_id"], ef["sha256"], ef["destino"])
    if r is None:
        return {"ok": False, "motivo": "arquivamento não está no PG (cópia não conferida — o original ficou)"}
    origem = Path(r["origem"])
    c = {"md5_declarado": r["md5"] == ef["md5"],
         "copia_no_indice": obter_destino().conferir(r["chave"], r["md5"]),
         "apagado_coerente": (not origem.exists()) if r["apagado"] else
         (origem.is_file() and md5_arquivo(origem) == r["md5"])}
    if ef.get("pedido_apagar") and not ef.get("ja_arquivado"):
        c["apagado_quando_pedido"] = bool(r["apagado"])
    c["ok"] = all(c.values())
    return c


def _efeito(payload: dict, ctx: Contexto, resultado: Resultado) -> bool:
    con = T.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        c = conferir(con, resultado.efeito)
    finally:
        con.close()
    resultado.efeito["conferencia"] = c
    return bool(c["ok"])


ESTAGIO = Estagio(handler=_handler, efeito=_efeito, recursos=["disco"], prioridade=80,
                  volta={"nos": ["vm2"], "nota": "fica quente na VM-2 (com quota) até o destino voltar"})


def publicar_indice() -> int:
    """O índice + 00-LEIAME do HD externo (regra do dono, 23/11): `tools.hd_indice --publicar`, como está."""
    from tools import hd_indice
    return hd_indice.main(["--publicar"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="E7 arquivar (O3.4)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("indice")
    ap.parse_args(argv)
    return publicar_indice()


if __name__ == "__main__":
    sys.exit(main())
