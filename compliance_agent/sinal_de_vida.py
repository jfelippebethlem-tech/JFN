"""Trabalho demorado que avisa que está andando. A corrente mata o trabalhador que passa de alguns minutos num documento; quem baixa
pacotes ou transcreve vídeo chama `pulsar()` a cada passo, e a corrente põe em `PULSO` o que fazer com o aviso.

29/12/2026: um vídeo de 1 min e quatro textos de processos com até 3.368 arquivos guardados foram mortos em pleno trabalho, cinco
vezes cada, até a quarentena. Fora da corrente, `pulsar()` não faz nada."""
from __future__ import annotations

from collections.abc import Callable

PULSO: Callable[[], None] | None = None


def pulsar() -> None:
    if PULSO is not None:
        PULSO()
