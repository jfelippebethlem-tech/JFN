"""Catracas de famílias do catálogo de falhas (~/vault/aprendizados/CATALOGO-DE-FALHAS.md) que só tinham regra escrita.
Varredura de 15/12/2026: cada família sem teste nem sensor que pegasse a recaída ganhou a sua aqui (ou um sensor)."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PRODUCAO = ("compliance_agent", "collectors", "tools")


def _fontes_de_producao():
    for d in PRODUCAO:
        for p in (RAIZ / d).rglob("*.py"):
            if "_arquivo" in p.parts or "/tests/" in str(p):
                continue
            yield p


def test_familia_28_menu_do_siafe_por_rotulo_e_id_so_de_reserva():
    """§28: o id `pt1:pt_npN:K:...` é a POSIÇÃO do item no menu; em outro sistema/versão aponta outro item e a sessão
    cai numa página de bloqueio que parece WAF. Em código de produção o id só aparece como ÚLTIMO recurso (`||`)."""
    rx = re.compile(r"getElementById\(\s*['\"]pt1:pt_np\d+:\d+:")
    culpados = []
    for p in _fontes_de_producao():
        for n, linha in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if rx.search(linha) and not linha.strip().startswith("||"):
                culpados.append(f"{p.relative_to(RAIZ)}:{n}")
    assert not culpados, f"clique do SIAFE pelo id posicional como 1ª opção (§28): {culpados}"


def test_familia_9_fontes_bloqueadas_seguem_no_modulo_de_limites():
    """§9: fonte que bloqueia não se tenta de novo pelo mesmo caminho. O registro canônico é
    compliance_agent/limites_de_fonte.py; as que já estão lá não podem sumir (CST-09: lista em fonte única)."""
    from compliance_agent import limites_de_fonte as L
    for fonte in ("LexML", "TCU", "SINAPI", "EMOP", "PNCP — ata de sessão", "TCE-RJ — jurisprudência"):
        assert L.limites(fonte), f"limite da fonte {fonte!r} sumiu de limites_de_fonte (§9)"


def test_familia_14_cron_com_caminho_relativo_sem_cd_e_acusado():
    from compliance_agent.fluxo.sensores import cron_sem_cd
    texto = ("SHELL=/bin/bash\n# comentário\n"
             "50 5 * * * .venv/bin/python tools/garantir_obs_iterj_mgs.py\n"
             "10 * * * * cd /home/ubuntu/JFN && .venv/bin/python tools/x.py >> data/x.log 2>&1\n"
             "*/5 * * * * /home/ubuntu/polimonitor/scripts/run.sh >> /home/ubuntu/x.log 2>&1\n"
             "@reboot tools/sobe.sh\n")
    assert cron_sem_cd(texto) == ["50 5 * * * .venv/bin/python tools/garantir_obs_iterj_mgs.py", "@reboot tools/sobe.sh"]
