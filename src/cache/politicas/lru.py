"""LRU — Least Recently Used: sai quem não é usado há mais tempo."""

from collections import OrderedDict


class PoliticaLRU:
    """
    Ordem de uso num OrderedDict: o fim é o mais recente, o começo é o mais
    antigo. Acessar move para o fim; a vítima é sempre o primeiro item.

    Todas as operações são O(1) — o OrderedDict é uma lista duplamente ligada
    com um índice por chave, exatamente a estrutura que o LRU pede.
    """

    nome = "lru"

    def __init__(self) -> None:
        # O valor não importa aqui; só a ordem das chaves.
        self._ordem: OrderedDict[str, None] = OrderedDict()

    def registrar_insercao(self, chave: str) -> None:
        self._ordem[chave] = None
        self._ordem.move_to_end(chave)

    def registrar_acesso(self, chave: str) -> None:
        if chave in self._ordem:
            self._ordem.move_to_end(chave)

    def remover(self, chave: str) -> None:
        self._ordem.pop(chave, None)

    def escolher_vitima(self) -> str | None:
        if not self._ordem:
            return None
        # next(iter(...)) devolve a primeira chave: a menos usada recentemente.
        return next(iter(self._ordem))

    def limpar(self) -> None:
        self._ordem.clear()
