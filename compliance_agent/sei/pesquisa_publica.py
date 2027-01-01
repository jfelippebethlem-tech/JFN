# -*- coding: utf-8 -*-
"""Pesquisa PÚBLICA do SEI-RJ como via de leitura dos processos que a unidade da casa vê como RESTRITO.

Achado de 27/11/2026 (sessão ubuntu-fe, a pedido do dono; amostra de 20 dos 4.923 de `data/sei_restritos.json`):
"Unidade atual não possui acesso ao processo restrito" é restrição da UNIDADE logada, não do público — 10/20 abrem
árvore + documentos pela pesquisa pública (link `md_pesq_documento_consulta_externa.php`, HTML e PDF), 6/20 mostram
só a árvore (tipo/data/unidade, sem link) e 4/20 não aparecem. O E2 descartava esses processos como ForaDeAlcance.

Só HTTP (sem navegador): a sessão de `tools.sei_rj_catalogo.Sessao` (captcha ddddocr). Armadilha medida: a resposta
do AJAX vem em iso-8859-1 — `r.json()` quebra; decodificar o conteúdo antes.

  buscar(sessao, processo) -> url da página pública do processo | None   (AJAX com o filtro do nº, 16 dígitos)
  ler_arvore(html) -> Arvore                                             (puro: a tabela tblDocumentos)
  classificar(arvore) -> PUBLICO_COM_DOCS | SO_ARVORE | NAO_ACHADO       (puro)
"""
from __future__ import annotations

import html as H
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field

from compliance_agent.dominio import processo_id as PI

BASE = "https://sei.rj.gov.br/sei/modulos/pesquisa/"
PUBLICO_COM_DOCS, SO_ARVORE, NAO_ACHADO = "PUBLICO_COM_DOCS", "SO_ARVORE", "NAO_ACHADO"

_RX_LINHA = re.compile(r'<tr class="infraTr(?:Clara|Escura)">(.*?)</tr>', re.S)
# a célula vai até a próxima: o documento sem link e sem cadeado sai com o `<td>` do número sem fechar, e as colunas andavam uma casa
# (26/12/2026: 13.159 documentos de 696 processos com a data no lugar do tipo e fora do alcance do par verificador + CRC)
_RX_CELULA = re.compile(r"<td\b[^>]*>(.*?)(?=<td\b|</td>|$)", re.S)
_RX_DOC_LINK = re.compile(r"window\.open\('(md_pesq_documento_consulta_externa\.php\?[^']+)'")
_RX_PROC_LINK = re.compile(r'href="([^"]*md_pesq_processo_exibir[^"]*)"')
_RX_TAG = re.compile(r"<[^>]+>")
# a chave que o próprio SEI põe na peça restrita, com a hipótese legal no `title`
_RX_CHAVE = re.compile(r'sei_chave_\w+\.svg"[^>]*title="([^"]*)"')


@dataclass
class Documento:
    numero: str
    tipo: str
    data: str
    inclusao: str
    unidade: str
    url: str | None                  # absoluta; None = documento sem link público
    hipotese: str = ""               # o que a chave do SEI diz; "" sem link = o SEI não o declara restrito (peça ainda nascendo)
    anexado: str = ""                # nº do processo, quando a linha é um processo anexado (outra árvore, não documento desta)


@dataclass
class Arvore:
    documentos: list[Documento] = field(default_factory=list)

    @property
    def com_link(self) -> list[Documento]:
        return [d for d in self.documentos if d.url]


def _texto(celula: str) -> str:
    return " ".join(H.unescape(_RX_TAG.sub(" ", celula)).split())


def ler_arvore(pagina: str) -> Arvore:
    """A tabela `tblDocumentos` da página pública do processo. Puro."""
    i = pagina.find('id="tblDocumentos"')
    if i < 0:
        return Arvore()
    fim = pagina.find("</table>", i)
    out = []
    for linha in _RX_LINHA.findall(pagina[i: fim if fim > 0 else None]):
        cel = _RX_CELULA.findall(linha)
        if len(cel) < 6:
            continue
        m = _RX_DOC_LINK.search(cel[1])
        k = _RX_CHAVE.search(cel[1])
        out.append(Documento(numero=_texto(cel[1]), tipo=_texto(cel[2]), data=_texto(cel[3]),
                             inclusao=_texto(cel[4]), unidade=_texto(cel[5]),
                             url=(BASE + H.unescape(m.group(1))) if m else None,
                             hipotese=_texto(k.group(1).replace("&#13", " ")) if k else "",
                             anexado=(PI.chave_processo(_texto(cel[1])) or "") if not m and "md_pesq_processo_exibir" in cel[1] else ""))
    return Arvore(out)


def classificar(arvore: Arvore | None) -> str:
    if arvore is None or not arvore.documentos:
        return NAO_ACHADO
    return PUBLICO_COM_DOCS if arvore.com_link else SO_ARVORE


_RX_MIOLO = re.compile(rb"(?is)<(script|style|head|title|noscript).*?</\1>")
TENTATIVAS_DESAFIO, PAUSA_DESAFIO_S = 4, 5.0


def eh_desafio(corpo: bytes) -> bool:
    """A resposta é a página do firewall do SEI (só script, sem uma palavra) e não o documento? 23/12/2026: 85 delas estavam
    guardadas como peça «em branco», e no lugar da árvore ela virava «processo não encontrado»."""
    if not corpo or len(corpo) > 20_000 or b"<script" not in corpo[:2000].lower() or b"<img" in corpo.lower():
        return False
    return b"eval(function(p,a,c,k" in corpo and not re.sub(rb"<[^>]+>", b"", _RX_MIOLO.sub(b"", corpo)).strip()


def pegar(baixar, url: str) -> bytes:
    """O corpo da URL. O firewall responde com a página dele de vez em quando: espera e pede de novo; se insistir, é FALHA."""
    for n in range(TENTATIVAS_DESAFIO):
        if n:
            time.sleep(PAUSA_DESAFIO_S * n)
        corpo = baixar(url)
        if not eh_desafio(corpo):
            # 01/01/2027: 11 anexos de 4 processos vieram como um .zip sem nada dentro (22 bytes) e entraram como documento lido
            return b"" if corpo[:4] == b"PK\x05\x06" else corpo
    raise RuntimeError(f"o firewall do SEI respondeu no lugar do conteúdo {TENTATIVAS_DESAFIO} vezes")


def resposta_ajax(conteudo: bytes) -> dict:
    """O JSON do AJAX da pesquisa (iso-8859-1 — `r.json()` quebra). Página no lugar dele: a falha diz o que veio."""
    try:
        return json.loads(conteudo.decode("iso-8859-1"))
    except json.JSONDecodeError as e:
        veio = "a página do firewall" if eh_desafio(conteudo) else repr(conteudo[:120])
        raise RuntimeError(f"pesquisa pública: no lugar do JSON veio {veio} ({len(conteudo)} bytes)") from e


# O índice da pesquisa cita o processo, mas o servidor não consegue abri-lo (registro sem processo público por trás): o
# público não o vê, e repetir não muda. 23/12/2026: 7 árvores da Saúde gastaram 5 tentativas cada e pararam em quarentena.
_ORFAO = "Atributo [StaProtocolo] não recebeu valor".encode("iso-8859-1")


def buscar(sessao, processo: str) -> str | None:
    """URL da página pública do processo (`sessao` = tools.sei_rj_catalogo.Sessao aberta), ou None se não aparece."""
    from tools.sei_rj_catalogo import AJAX, FORM
    digitos = re.sub(r"\D", "", processo)
    dados = [("q", "*"), ("partialfields", f"sta_prot:P AND prot_pesq:*{digitos}*"), ("chkSinProcessos", "P"),
             ("hdnFlagPesquisa", "1")]
    r = None

    def pedir(url: str) -> bytes:
        nonlocal r
        r = sessao.c.post(url, content=urllib.parse.urlencode(dados),
                          headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                                   "X-Requested-With": "XMLHttpRequest", "Referer": FORM})
        return r.content
    corpo = pegar(pedir, AJAX.format(inicio=0))           # 23/12/2026: 7 árvores em quarentena por página do firewall aqui
    if not corpo.strip():
        # 16/12/2026: 15 árvores com «JSONDecodeError: Expecting value» — o AJAX devolveu corpo vazio. É transitório (o job
        # volta com backoff); a mensagem diz o que houve em vez do traceback do json
        raise RuntimeError(f"pesquisa pública: AJAX respondeu vazio (HTTP {r.status_code}) para {processo}")
    if _ORFAO in corpo:
        return None
    links = _RX_PROC_LINK.findall(resposta_ajax(corpo).get("html") or "")
    if not links:
        return None
    u = H.unescape(links[0])
    return u if u.startswith("http") else BASE + u.split("/")[-1]


def consultar(sessao, processo: str) -> tuple[str, Arvore | None]:
    """(classe, árvore) do processo pela pesquisa pública."""
    url = buscar(sessao, processo)
    if url is None:
        return NAO_ACHADO, None
    arv = ler_arvore(pegar(lambda u: sessao.c.get(u).text.encode(), url).decode())
    return classificar(arv), arv


# ── a pesquisa pública como NAVEGADOR do E2/E3 (mesma interface do NavegadorSEI: arvore / capturar) ─────────────────
VIA = "pesquisa_publica"
VIA_CONFERENCIA = "conferencia_autenticidade"
VAZIO = "a pesquisa pública abriu o link e devolveu 0 byte"      # HTTP 200 vazio; lido ao vivo em 360018/001916/2026, 26/12/2026


def _doc_arvore(d: Documento, pares: dict[str, str] | None = None) -> dict:
    """Documento público no formato da árvore do E2 (`{t, u, restrito, id_documento}`): o título com o nº entre
    parênteses dá o MESMO doc_id do domínio que a árvore do SEI daria; `id_documento` = `p<nº>` (a página pública não
    expõe o id interno — o prefixo deixa claro de onde veio e muda a identidade se a via logada um dia abrir)."""
    crc = (pares or {}).get(d.numero) if d.url is None else None
    # O3.8 d: sem link mas com o par verificador+CRC no acervo = obtível pela Conferência de Autenticidade
    return {"t": f"{d.tipo} ({d.numero})", "u": d.url or "", "restrito": d.url is None and not crc,
            "id_documento": f"p{d.numero}", "data": d.data, "unidade": d.unidade,
            # o anexado fica no lugar dele: tirá-lo deslocaria a posição (nome do arquivo, OCR antigo) e o hash da árvore
            **({"anexado": d.anexado} if d.anexado else {"hipotese": d.hipotese} if d.hipotese else {"sem_chave": True} if d.url is None and not crc else {}), **({"crc": crc, "verificador": d.numero} if crc else {})}


def _doc_do_par(verificador: str, crc: str) -> dict:
    """Documento conhecido só pelo par verificador + CRC (processo sem árvore pública): mesmo doc_id e mesmo id_documento
    que ele teria na árvore; o tipo a Conferência não diz antes de abrir."""
    return {"t": f"Documento ({verificador})", "u": "", "restrito": False, "id_documento": f"p{verificador}", "crc": crc,
            "verificador": verificador}


class NavegadorPublico:
    """O E2 e o E3 pela pesquisa pública (só HTTP). `sessao` = tools.sei_rj_catalogo.Sessao (aberta na 1ª chamada);
    `baixar(url) -> bytes` injetável nos testes."""

    def __init__(self, sessao=None, baixar=None, consultar_fn=None, pares=None, conferir_fn=None):
        self._sessao, self._baixar, self._consultar = sessao, baixar, consultar_fn or consultar
        self._pares, self._conferir = dict(pares or {}), conferir_fn
        self._docs: dict[str, list[dict]] = {}
        self._parciais: set[str] = set()      # sem árvore pública: os documentos vieram dos pares

    def _s(self):
        if self._sessao is None:
            from tools.sei_rj_catalogo import Sessao
            self._sessao = Sessao()
            self._sessao.abrir()
        return self._sessao

    def _arvore(self, processo: str) -> list[dict]:
        if processo not in self._docs:
            _classe, arv = self._consultar(self._s(), processo)
            self._docs[processo] = [_doc_arvore(d, self._pares) for d in (arv.documentos if arv else [])]
            if not self._docs[processo] and self._pares:
                self._docs[processo] = [_doc_do_par(v, c) for v, c in sorted(self._pares.items())]
                self._parciais.add(processo)
        return self._docs[processo]

    def arvore(self, processo: str, pagina: int):
        from compliance_agent.aplicacao.estagios.arvore import PaginaArvore
        docs = self._arvore(processo)
        return PaginaArvore(docs=list(docs), proxima=None, sem_resultado=not docs,
                            relacionados=sorted({d["anexado"] for d in docs if d.get("anexado")} - {processo}),
                            via=VIA_CONFERENCIA if processo in self._parciais else VIA)

    def _original(self, processo: str, x: dict) -> bytes:
        """O ORIGINAL pela Conferência de Autenticidade (par do acervo). b"" = o SEI não confirmou (fica omitido)."""
        from compliance_agent.sei import conferencia_autenticidade as CA
        par = CA.Par(x["verificador"], x["crc"], processo)
        if self._conferir is not None:
            o = self._conferir(par)
        else:
            import ddddocr
            self._ocr = getattr(self, "_ocr", None) or ddddocr.DdddOcr(show_ad=False)
            o = CA.conferir(self._s().c, self._ocr, par)
        return o.conteudo if o else b""

    def capturar(self, processo: str, guardados: dict, raiz):
        """Baixa os documentos com link que faltam (delta pelos guardados) e grava a pasta no FORMATO da íntegra
        (`manifest.json` + `donos.json` + `NNN.pdf|.html`): o E3 apura, grava e confere pelo mesmo contrato."""
        from pathlib import Path

        from compliance_agent import captura_delta as CD
        docs = self._arvore(processo)
        outdir = Path(raiz) / f"integra_{PI.pasta(processo)}"
        outdir.mkdir(parents=True, exist_ok=True)
        manter = {e["i"] for e in CD.plano_de_captura(docs, CD.carregar_guardados(guardados))["manter"]}
        donos_p = outdir / "donos.json"
        donos = json.loads(donos_p.read_text(encoding="utf-8")) if donos_p.exists() else {}
        baixar = self._baixar or (lambda u: self._s().c.get(u).content)
        manifest, falhas = [], 0
        for i, x in enumerate(docs):
            idd = x["id_documento"]
            ok, nome, v = False, "", None
            # 26/12/2026: sem motivo escrito, 288 documentos de 165 processos foram dados por perdidos sem ninguém saber por quê
            motivo = ("não tentado: processo anexado, com árvore própria" if x.get("anexado")
                      else "não tentado: a pesquisa pública lista o documento sem link")
            if i in manter:
                v = "delta_guardado"
            elif x["u"] or x.get("crc"):
                via_doc = VIA if x["u"] else VIA_CONFERENCIA
                motivo = VAZIO if x["u"] else "a Conferência de Autenticidade não confirmou o par"
                try:
                    corpo = pegar(baixar, x["u"]) if x["u"] else self._original(processo, x)
                except (OSError, RuntimeError, ValueError) as e:      # rede: o documento fica omitido (recaptura)
                    corpo, v = b"", f"falhou: {type(e).__name__}"
                    motivo = f"{type(e).__name__}: {str(e)[:120]}"
                if corpo:
                    nome = f"{i:03d}{'.pdf' if corpo[:4] == b'%PDF' else '.html'}"
                    (outdir / nome).unlink(missing_ok=True)      # cópia unida por hardlink: nunca regravar no lugar
                    (outdir / nome).write_bytes(corpo)
                    donos[nome] = idd
                    ok, v = True, via_doc
                else:
                    falhas += 1
            manifest.append({"i": i, "arquivo": nome, "titulo": x["t"], "contexto": "", "url": x["u"],
                             "id_documento": idd, "ok": ok, **({} if ok or i in manter else {"motivo": motivo}),
                             **({"via": v} if v else {}), **({"restrito": True} if x.get("restrito") else {})})
        donos_p.write_text(json.dumps(donos), encoding="utf-8")
        (outdir / "manifest.json").write_text(json.dumps({
            "processo": processo, "total_arvore": len(docs), "completo": falhas == 0 and processo not in self._parciais,
            "origem": VIA_CONFERENCIA if processo in self._parciais else VIA, "pdf_lotes": {}, "docs": manifest}, ensure_ascii=False), encoding="utf-8")
        return outdir
