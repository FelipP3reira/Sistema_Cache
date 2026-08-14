"""Contrato das políticas de evicção.

Uma política decide **quem sai** quando o cache enche. Ela não guarda valores —
só a informação de ordem/frequência que precisa para escolher a vítima. Isso
mantém o armazenamento separado da regra de descarte, e é o que permite trocar
LRU por LFU sem tocar no cache.
"""

from typing import Protocol


class Politica(Protocol):
    """Toda política implementa estes quatro momentos da vida de uma chave."""

    @property
    def nome(self) -> str:
        """Identificador curto, usado nas métricas e no log."""
        ...

    def registrar_insercao(self, chave: str) -> None:
        """Uma chave nova entrou no cache."""
        ...

    def registrar_acesso(self, chave: str) -> None:
        """Uma chave existente foi lida (ou sobrescrita)."""
        ...

    def remover(self, chave: str) -> None:
        """A chave saiu do cache por fora (expirou, foi invalidada)."""
        ...

    def escolher_vitima(self) -> str | None:
        """Qual chave descartar agora. None quando não há candidata."""
        ...

    def limpar(self) -> None:
        """Esquece tudo."""
        ...
