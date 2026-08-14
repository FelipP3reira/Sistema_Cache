"""Cache de duas camadas: memória local (L1) + Redis (L2)."""

import asyncio
import contextlib
import json
from collections.abc import Callable, Coroutine
from typing import Any

from redis.asyncio import Redis

from cache.memoria import CacheEmMemoria
from cache.metricas import Metricas
from cache.redis_camada import CacheRedis
from cache.single_flight import SingleFlight

CANAL_INVALIDACAO = "cache:invalidacao"


class CacheEmCamadas:
    """
    L1 na memória do processo, L2 no Redis, com invalidação coerente.

    Ler tenta L1 → L2 → origem. Escrever grava nas duas. O problema difícil é a
    **coerência entre instâncias**: cada processo tem o próprio L1, então
    invalidar no Redis não basta — a cópia local dos outros continuaria servindo
    dado velho.

    A solução é um canal de pub/sub: quem invalida publica a chave (ou a tag), e
    todas as instâncias derrubam o L1 correspondente. A instância que originou o
    aviso ignora a própria mensagem, identificada por um id de origem.
    """

    def __init__(
        self,
        redis: Redis,
        capacidade_local: int = 256,
        politica: str = "lru",
        ttl_padrao: float | None = 60.0,
        prefixo: str = "cache",
        id_instancia: str | None = None,
    ) -> None:
        self.metricas = Metricas()
        self.local = CacheEmMemoria(
            capacidade=capacidade_local,
            politica=politica,
            ttl_padrao=ttl_padrao,
            metricas=self.metricas,
        )
        self.remoto = CacheRedis(redis, prefixo=prefixo)
        self.ttl_padrao = ttl_padrao

        self._redis = redis
        self._single_flight = SingleFlight()
        self._id = id_instancia or f"instancia-{id(self):x}"
        self._escuta: asyncio.Task[None] | None = None
        self._pronto = asyncio.Event()

    # ------------------------------------------------------------------ leitura

    async def obter(self, chave: str) -> Any | None:
        """
        Busca em L1 e depois em L2, sem consultar a origem.

        As métricas são lançadas aqui, e não dentro de cada camada: uma falta no
        L1 que vira acerto no L2 é um **acerto** do ponto de vista de quem usa o
        cache — o que interessa é se a origem foi poupada.
        """
        valor = self.local.obter(chave, contar_metricas=False)
        if valor is not None:
            self.metricas.registrar_acerto("memoria")
            return valor

        valor = await self.remoto.obter(chave)
        if valor is not None:
            # Promove para o L1: a próxima leitura nem sai do processo. A
            # escrita local não conta como acerto — quem conta é a linha abaixo.
            self.local.guardar(chave, valor, ttl=self.ttl_padrao)
            self.metricas.registrar_acerto("redis")
            return valor

        self.metricas.registrar_erro()
        return None

    async def obter_ou_calcular(
        self,
        chave: str,
        calcular: Callable[[], Coroutine[object, object, Any]],
        ttl: float | None = None,
        tags: frozenset[str] | set[str] | None = None,
    ) -> Any:
        """
        **Cache-aside** com proteção de stampede.

        A ordem aqui é deliberada. O L1 é consultado **fora** do single-flight,
        porque é memória local: barato, e o caso comum (acerto) não deve esperar
        por trava nenhuma. Da falta em diante — L2 e origem — tudo acontece
        **dentro** do voo.

        Isso importa mais do que parece: se o L2 ficasse fora, mil requisições
        simultâneas fariam mil consultas ao Redis antes de uma só ir ao banco.
        Protegeríamos a origem e afogaríamos o cache — que foi exatamente o que
        o teste de stampede pegou (o pool de conexões estourava).
        """
        valor = self.local.obter(chave, contar_metricas=False)
        if valor is not None:
            self.metricas.registrar_acerto("memoria")
            return valor

        async def buscar_e_guardar() -> Any:
            # Outra tarefa pode ter populado o L1 enquanto esperávamos a vez.
            existente = self.local.obter(chave, contar_metricas=False)
            if existente is not None:
                self.metricas.registrar_acerto("memoria")
                return existente

            do_redis = await self.remoto.obter(chave)
            if do_redis is not None:
                self.local.guardar(chave, do_redis, ttl=ttl or self.ttl_padrao, tags=tags)
                self.metricas.registrar_acerto("redis")
                return do_redis

            self.metricas.registrar_erro()
            novo = await calcular()
            await self.guardar(chave, novo, ttl=ttl, tags=tags)
            return novo

        return await self._single_flight.executar(chave, buscar_e_guardar)

    # ------------------------------------------------------------------ escrita

    async def guardar(
        self,
        chave: str,
        valor: Any,
        ttl: float | None = None,
        tags: frozenset[str] | set[str] | None = None,
    ) -> None:
        """Grava nas duas camadas."""
        prazo = ttl if ttl is not None else self.ttl_padrao
        self.local.guardar(chave, valor, ttl=prazo, tags=tags)
        await self.remoto.guardar(chave, valor, ttl=prazo, tags=tags)

    async def escrever(
        self,
        chave: str,
        valor: Any,
        persistir: Callable[[], Coroutine[object, object, None]],
        ttl: float | None = None,
        tags: frozenset[str] | set[str] | None = None,
    ) -> None:
        """
        **Write-through**: grava na origem primeiro e só então no cache. Se a
        persistência falhar, o cache não guarda um valor que não existe lá —
        que é justamente o que torna esta estratégia mais segura que a
        write-behind.
        """
        await persistir()
        await self.guardar(chave, valor, ttl=ttl, tags=tags)
        # Avisa as outras instâncias: o L1 delas ficou velho.
        await self._publicar({"tipo": "chave", "alvo": chave})

    # -------------------------------------------------------------- invalidação

    async def invalidar(self, chave: str) -> None:
        self.local.invalidar(chave)
        await self.remoto.invalidar(chave)
        await self._publicar({"tipo": "chave", "alvo": chave})

    async def invalidar_por_tag(self, tag: str) -> int:
        chaves = await self.remoto.invalidar_por_tag(tag)
        local = self.local.invalidar_por_tag(tag)
        await self._publicar({"tipo": "tag", "alvo": tag})
        return max(len(chaves), local)

    async def limpar(self) -> None:
        self.local.limpar()
        await self.remoto.limpar()

    # ------------------------------------------------------------------ pub/sub

    async def iniciar(self) -> None:
        """Assina o canal de invalidação. Chamar na subida da aplicação."""
        if self._escuta is not None:
            return
        self._escuta = asyncio.create_task(self._escutar())
        # Espera a assinatura estar de pé para não perder o primeiro aviso.
        await asyncio.wait_for(self._pronto.wait(), timeout=5)

    async def parar(self) -> None:
        if self._escuta is None:
            return
        self._escuta.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._escuta
        self._escuta = None
        self._pronto.clear()

    async def _escutar(self) -> None:
        assinatura = self._redis.pubsub()
        await assinatura.subscribe(CANAL_INVALIDACAO)
        self._pronto.set()
        try:
            async for mensagem in assinatura.listen():
                if mensagem.get("type") != "message":
                    continue
                self._aplicar_invalidacao(mensagem.get("data"))
        finally:
            with contextlib.suppress(Exception):
                await assinatura.unsubscribe(CANAL_INVALIDACAO)
                await assinatura.aclose()  # type: ignore[no-untyped-call]

    def _aplicar_invalidacao(self, dados: bytes | str | None) -> None:
        if dados is None:
            return
        try:
            aviso = json.loads(dados)
        except (json.JSONDecodeError, TypeError):
            return

        # A própria origem já invalidou o L1 dela.
        if aviso.get("origem") == self._id:
            return

        alvo = aviso.get("alvo")
        if not isinstance(alvo, str):
            return

        if aviso.get("tipo") == "tag":
            self.local.invalidar_por_tag(alvo)
        else:
            self.local.invalidar(alvo)

    async def _publicar(self, aviso: dict[str, str]) -> None:
        aviso = {**aviso, "origem": self._id}
        await self._redis.publish(CANAL_INVALIDACAO, json.dumps(aviso))
