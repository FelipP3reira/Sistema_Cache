"""TTL — descarte por tempo de vida, com FIFO como desempate."""

from collections import OrderedDict
from collections.abc import Callable


class PoliticaTTL:
    """
    Política orientada a prazo: a vítima preferida é sempre uma chave **já
    expirada**. Quando ninguém expirou e mesmo assim é preciso abrir espaço,
    cai para FIFO — sai a mais antiga.

    O tempo de expiração de cada entrada é do cache (que já o guarda para
    responder `obter`); a política só precisa saber quem venceu, então recebe
    isso por um callback. Assim a regra de prazo mora num lugar só.
    """

    nome = "ttl"

    def __init__(self, expirou: Callable[[str], bool]) -> None:
        self._expirou = expirou
        # Ordem de entrada — o desempate quando nada expirou.
        self._ordem: OrderedDict[str, None] = OrderedDict()

    def registrar_insercao(self, chave: str) -> None:
        # Reinserir renova a posição na fila: a entrada é nova de fato.
        self._ordem.pop(chave, None)
        self._ordem[chave] = None

    def registrar_acesso(self, chave: str) -> None:
        # Ler não estende a vida útil: o prazo é do dado, não do uso.
        return None

    def remover(self, chave: str) -> None:
        self._ordem.pop(chave, None)

    def escolher_vitima(self) -> str | None:
        if not self._ordem:
            return None

        # Prefere descartar lixo (já expirado) a jogar fora dado ainda válido.
        for chave in self._ordem:
            if self._expirou(chave):
                return chave

        return next(iter(self._ordem))

    def limpar(self) -> None:
        self._ordem.clear()
