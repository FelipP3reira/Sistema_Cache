"""Cache em memória, com política de evicção trocável e TTL por entrada."""

import time
from dataclasses import dataclass, field
from typing import Any

from cache.metricas import Metricas
from cache.politicas.base import Politica
from cache.politicas.lfu import PoliticaLFU
from cache.politicas.lru import PoliticaLRU
from cache.politicas.ttl import PoliticaTTL

NomePolitica = str


@dataclass
class Entrada:
    """Um valor guardado, com prazo e etiquetas."""

    valor: Any
    expira_em: float | None = None
    tags: frozenset[str] = field(default_factory=frozenset)

    def expirou(self, agora: float | None = None) -> bool:
        if self.expira_em is None:
            return False
        return (agora if agora is not None else time.monotonic()) >= self.expira_em


class CacheEmMemoria:
    """
    Armazenamento local com capacidade máxima. Quem sai quando enche é decidido
    pela política; o cache só executa a escolha.

    O TTL é verificado de forma preguiçosa: uma entrada vencida continua
    ocupando espaço até ser lida ou até virar vítima. É de propósito — varrer o
    cache atrás de vencidos custa mais do que vale, e a política de TTL já dá
    preferência a eles na hora de descartar.
    """

    def __init__(
        self,
        capacidade: int = 128,
        politica: NomePolitica | Politica = "lru",
        ttl_padrao: float | None = None,
        metricas: Metricas | None = None,
    ) -> None:
        if capacidade <= 0:
            raise ValueError("A capacidade precisa ser maior que zero.")

        self.capacidade = capacidade
        self.ttl_padrao = ttl_padrao
        self.metricas = metricas if metricas is not None else Metricas()

        self._dados: dict[str, Entrada] = {}
        # tag → chaves marcadas com ela, para invalidar em grupo.
        self._por_tag: dict[str, set[str]] = {}
        self._politica: Politica = self._montar_politica(politica)

    def _montar_politica(self, politica: NomePolitica | Politica) -> Politica:
        if not isinstance(politica, str):
            return politica

        nome = politica.lower()
        if nome == "lru":
            return PoliticaLRU()
        if nome == "lfu":
            return PoliticaLFU()
        if nome == "ttl":
            # A política de TTL pergunta ao cache quem já venceu.
            return PoliticaTTL(self._chave_expirou)
        raise ValueError(f"Política desconhecida: {politica}")

    def _chave_expirou(self, chave: str) -> bool:
        entrada = self._dados.get(chave)
        return entrada is not None and entrada.expirou()

    @property
    def politica(self) -> str:
        return self._politica.nome

    def __len__(self) -> int:
        return len(self._dados)

    def obter(self, chave: str, contar_metricas: bool = True) -> Any | None:
        """
        Valor guardado, ou None se ausente ou vencido.

        `contar_metricas=False` serve ao cache de duas camadas: lá o acerto ou
        erro é contabilizado depois de consultar as duas, senão uma falta no L1
        que vira acerto no L2 seria contada como erro.
        """
        entrada = self._dados.get(chave)

        if entrada is None:
            if contar_metricas:
                self.metricas.registrar_erro()
            return None

        if entrada.expirou():
            # Vencida: sai agora e conta como erro, não como acerto.
            self._descartar(chave)
            self.metricas.registrar_expiracao()
            if contar_metricas:
                self.metricas.registrar_erro()
            return None

        self._politica.registrar_acesso(chave)
        if contar_metricas:
            self.metricas.registrar_acerto("memoria")
        return entrada.valor

    def tem(self, chave: str) -> bool:
        """Consulta sem mexer nas métricas nem na ordem de uso."""
        entrada = self._dados.get(chave)
        return entrada is not None and not entrada.expirou()

    def guardar(
        self,
        chave: str,
        valor: Any,
        ttl: float | None = None,
        tags: frozenset[str] | set[str] | None = None,
    ) -> None:
        prazo = ttl if ttl is not None else self.ttl_padrao
        expira_em = time.monotonic() + prazo if prazo is not None else None
        etiquetas = frozenset(tags) if tags else frozenset()

        ja_existia = chave in self._dados
        if ja_existia:
            # Sobrescrever troca as tags: as antigas deixam de valer.
            self._desvincular_tags(chave)

        self._dados[chave] = Entrada(valor=valor, expira_em=expira_em, tags=etiquetas)
        self._vincular_tags(chave, etiquetas)

        if ja_existia:
            self._politica.registrar_acesso(chave)
        else:
            self._politica.registrar_insercao(chave)

        self.metricas.registrar_escrita()
        self._abrir_espaco()

    def _abrir_espaco(self) -> None:
        """Descarta até caber na capacidade."""
        while len(self._dados) > self.capacidade:
            vitima = self._politica.escolher_vitima()
            if vitima is None:
                # Sem candidata: nada a fazer, evita laço infinito.
                return
            self._descartar(vitima)
            self.metricas.registrar_evicao()

    def _descartar(self, chave: str) -> None:
        self._desvincular_tags(chave)
        self._dados.pop(chave, None)
        self._politica.remover(chave)

    def _vincular_tags(self, chave: str, tags: frozenset[str]) -> None:
        for tag in tags:
            self._por_tag.setdefault(tag, set()).add(chave)

    def _desvincular_tags(self, chave: str) -> None:
        entrada = self._dados.get(chave)
        if entrada is None:
            return
        for tag in entrada.tags:
            chaves = self._por_tag.get(tag)
            if chaves is None:
                continue
            chaves.discard(chave)
            if not chaves:
                del self._por_tag[tag]

    def invalidar(self, chave: str) -> bool:
        """Remove uma chave. Devolve se ela existia."""
        if chave not in self._dados:
            return False
        self._descartar(chave)
        self.metricas.registrar_invalidacao()
        return True

    def invalidar_por_tag(self, tag: str) -> int:
        """Remove todas as chaves marcadas com a etiqueta. Devolve quantas."""
        chaves = list(self._por_tag.get(tag, ()))
        for chave in chaves:
            self._descartar(chave)
        if chaves:
            self.metricas.registrar_invalidacao(len(chaves))
        return len(chaves)

    def limpar(self) -> None:
        self._dados.clear()
        self._por_tag.clear()
        self._politica.limpar()

    def chaves(self) -> list[str]:
        """Chaves ainda válidas — útil em teste e inspeção."""
        agora = time.monotonic()
        return [c for c, e in self._dados.items() if not e.expirou(agora)]

    def remover_expiradas(self) -> int:
        """
        Varredura ativa opcional. O caminho normal é preguiçoso; isto existe
        para quem prefere pagar a limpeza fora da hora da leitura.
        """
        agora = time.monotonic()
        vencidas = [c for c, e in self._dados.items() if e.expirou(agora)]
        for chave in vencidas:
            self._descartar(chave)
            self.metricas.registrar_expiracao()
        return len(vencidas)
