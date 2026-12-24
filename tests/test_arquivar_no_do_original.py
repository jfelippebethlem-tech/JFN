"""E7: o job vai ao nó que guarda o original, sem pingue-pongue (5/12/2026: 254 quarentenas com o PDF no it-campo)."""
from compliance_agent.aplicacao.estagios import arquivar as E7


class _Con:
    def __init__(self, no, onde=()):
        self.no, self.onde, self.sql = no, onde, []

    def execute(self, sql, params):
        self.sql.append(sql)
        return self

    def __iter__(self):                                   # `binario_onde.copias`
        return iter([(n, f"/{n}/x.pdf") for n in self.onde])

    def fetchone(self):
        return None if self.no is None else (self.no,)


NOS = {"nos": ["vm2", "itcampo"]}


def test_versao_baixada_no_outro_no_vai_para_la_e_la_nao_volta():
    assert E7.no_do_original(_Con("itcampo"), "p", "sei:1", "abc", NOS, "vm2") == "itcampo"
    assert E7.no_do_original(_Con("itcampo"), "p", "sei:1", "abc", NOS, "itcampo") is None   # o apontado não devolve


def test_item_legado_sem_aquisicao_vai_ao_itcampo_so_a_partir_de_outro_no():
    pl = {**NOS, "rel": "integra_x/001.pdf"}
    assert E7.no_do_original(_Con(None), "p", "sei:1", "abc", pl, "vm2") == "itcampo"
    assert E7.no_do_original(_Con(None), "p", "sei:1", "abc", pl, "itcampo") is None
    assert E7.no_do_original(_Con("vm2"), "p", "sei:1", "abc", pl, "itcampo") == "vm2"      # aquisição manda (lá não volta)


def test_no_unico_ou_sem_pista_cai_no_erro_normal():
    assert E7.no_do_original(_Con("itcampo"), "p", "sei:1", "abc", {"nos": ["vm2"]}, "vm2") is None
    assert E7.no_do_original(_Con(None), "p", "sei:1", "abc", NOS, "vm2") is None


def test_indice_por_sha_leva_ao_no_que_tem_o_arquivo_hoje():
    """23/12/2026: capturado pela VM-3, reservado pela VM-2, PDF no it-campo → 2.120 na quarentena em 18 min."""
    assert E7.no_do_original(_Con("vm3", ["itcampo", "vm3"]), "p", "sei:1", "abc", NOS, "vm2") == "itcampo"
    assert E7.no_do_original(_Con("vm3", ["vm3"]), "p", "sei:1", "abc", {"nos": ["itcampo", "vm2", "vm3"]}, "itcampo") == "vm3"


def test_indice_velho_ou_vazio_nao_faz_pingue_pongue():
    assert E7.no_do_original(_Con("vm3", ["vm2", "itcampo"]), "p", "sei:1", "abc", NOS, "vm2") is None   # diz que está aqui e não está
    assert E7.no_do_original(_Con("vm3"), "p", "sei:1", "abc", NOS, "vm2") is None
    assert E7.no_do_original(_Con("vm2"), "p", "sei:1", "abc", {**NOS, "rel": "x/1.pdf"}, "vm2") is None


def test_ocr_pendente_e_espera_e_nao_gasta_tentativa():
    from compliance_agent.fluxo.fila import Adiado
    e = E7.OcrPendente("p sei:1: 2 página(s) escaneada(s) sem OCR terminado")
    assert isinstance(e, Adiado) and isinstance(e, RuntimeError) and e.reabre_em is not None


def test_copia_do_cache_nao_e_o_original(monkeypatch):
    """23/12/2026: it-campo só com a cópia do cache da porta e o original no disco da VM-3 — a vez é da VM-3."""
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [
        ("itcampo", "/home/x/.cache/jfn-frio/home/x/JFN-worker/data/sei_cache/integra_1/001.pdf"),
        ("vm3", "/home/y/JFN-worker/data/sei_cache/integra_1/001.pdf")])
    nos = {"nos": ["itcampo", "vm2", "vm3"]}
    assert E7.no_do_original(_Con(None), "p", "sei:1", "abc", nos, "vm2") == "vm3"
    assert E7.no_do_original(_Con(None), "p", "sei:1", "abc", nos, "itcampo") == "vm3"      # não fica preso no cache
