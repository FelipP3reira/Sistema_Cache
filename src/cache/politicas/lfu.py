"""LFU — Least Frequently Used: sai quem é menos usado."""

from collections import OrderedDict, defaultdict


class PoliticaLFU:
    """
    LFU com todas as operações em O(1), pelo esquema de baldes por frequência.

    A implementação ingênua varre o cache atrás do menor contador — O(n) a cada
    evicção. Aqui há três estruturas que se sustentam:

    - `_frequencia`: chave → quantas vezes foi usada;
    - `_baldes`: frequência → chaves com aquela frequência, **em ordem de uso**;
    - `_min_frequencia`: a menor frequência que ainda tem alguém.

    Achar a vítima é olhar o balde da frequência mínima. Como cada balde é um
    OrderedDict, o desempate entre chaves de mesma frequência é o LRU — o mais
    antigo dos igualmente impopulares sai primeiro, que é o critério certo.
    """

    nome = "lfu"

    def __init__(self) -> None:
        self._frequencia: dict[str, int] = {}
        self._baldes: defaultdict[int, OrderedDict[str, None]] = defaultdict(OrderedDict)
        self._min_frequencia = 0

    def registrar_insercao(self, chave: str) -> None:
        # Chave nova nasce com frequência 1 — e passa a ser o novo mínimo.
        self._frequencia[chave] = 1
        self._baldes[1][chave] = None
        self._min_frequencia = 1

    def registrar_acesso(self, chave: str) -> None:
        atual = self._frequencia.get(chave)
        if atual is None:
            return

        # Promove a chave para o balde seguinte.
        del self._baldes[atual][chave]
        if not self._baldes[atual]:
            del self._baldes[atual]
            # O balde mínimo esvaziou: o novo mínimo é a frequência seguinte,
            # porque a chave que saiu dele acabou de subir para atual + 1.
            if self._min_frequencia == atual:
                self._min_frequencia = atual + 1

        nova = atual + 1
        self._frequencia[chave] = nova
        self._baldes[nova][chave] = None

    def remover(self, chave: str) -> None:
        frequencia = self._frequencia.pop(chave, None)
        if frequencia is None:
            return

        balde = self._baldes.get(frequencia)
        if balde is not None:
            balde.pop(chave, None)
            if not balde:
                del self._baldes[frequencia]
                if self._min_frequencia == frequencia:
                    # Sem o balde mínimo, recalcula: é raro (só quando alguém é
                    # removido por fora) e o custo fica restrito a este caso.
                    self._min_frequencia = min(self._baldes, default=0)

    def escolher_vitima(self) -> str | None:
        balde = self._baldes.get(self._min_frequencia)
        if not balde:
            return None
        # Primeiro do balde: entre os menos frequentes, o menos recente.
        return next(iter(balde))

    def limpar(self) -> None:
        self._frequencia.clear()
        self._baldes.clear()
        self._min_frequencia = 0

    def frequencia_de(self, chave: str) -> int:
        """Exposto para os testes e para a inspeção em desenvolvimento."""
        return self._frequencia.get(chave, 0)
