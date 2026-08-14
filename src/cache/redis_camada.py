"""Camada remota (L2) sobre Redis."""

import json
from typing import Any

from redis.asyncio import Redis


class CacheRedis:
    """
    Camada compartilhada entre instâncias. Guarda JSON — legível no
    `redis-cli`, e sem o risco de desserializar objeto arbitrário que o pickle
    traria.

    As tags viram conjuntos (`SET`) no próprio Redis: `tag:<nome>` lista as
    chaves marcadas, então invalidar um grupo não exige varrer o keyspace (o
    `KEYS` é justamente o que não se deve fazer em produção).
    """

    def __init__(self, redis: Redis, prefixo: str = "cache") -> None:
        self._redis = redis
        self._prefixo = prefixo

    def _chave(self, chave: str) -> str:
        return f"{self._prefixo}:v:{chave}"

    def _chave_tag(self, tag: str) -> str:
        return f"{self._prefixo}:t:{tag}"

    async def obter(self, chave: str) -> Any | None:
        bruto = await self._redis.get(self._chave(chave))
        if bruto is None:
            return None
        try:
            return json.loads(bruto)
        except json.JSONDecodeError:
            # Valor corrompido ou gravado por outra versão: trata como ausente
            # e deixa o cache repopular.
            await self._redis.delete(self._chave(chave))
            return None

    async def guardar(
        self,
        chave: str,
        valor: Any,
        ttl: float | None = None,
        tags: frozenset[str] | set[str] | None = None,
    ) -> None:
        dados = json.dumps(valor, ensure_ascii=False, default=str)
        nome = self._chave(chave)

        pipe = self._redis.pipeline()
        if ttl is not None and ttl > 0:
            pipe.set(nome, dados, px=int(ttl * 1000))
        else:
            pipe.set(nome, dados)

        for tag in tags or ():
            pipe.sadd(self._chave_tag(tag), chave)
            # A tag não pode viver para sempre se ninguém a limpar.
            if ttl is not None and ttl > 0:
                pipe.expire(self._chave_tag(tag), int(ttl) + 60)

        await pipe.execute()

    async def invalidar(self, chave: str) -> bool:
        removidas = await self._redis.delete(self._chave(chave))
        return bool(removidas)

    async def invalidar_por_tag(self, tag: str) -> list[str]:
        """Apaga o grupo e devolve as chaves atingidas (para avisar o L1)."""
        nome_tag = self._chave_tag(tag)
        chaves: set[bytes | str] = await self._redis.smembers(nome_tag)
        if not chaves:
            await self._redis.delete(nome_tag)
            return []

        nomes = [c.decode() if isinstance(c, bytes) else c for c in chaves]
        pipe = self._redis.pipeline()
        for chave in nomes:
            pipe.delete(self._chave(chave))
        pipe.delete(nome_tag)
        await pipe.execute()
        return nomes

    async def limpar(self) -> None:
        """Apaga só o que é deste prefixo — não toca no resto do banco."""
        async for chave in self._redis.scan_iter(match=f"{self._prefixo}:*", count=200):
            await self._redis.delete(chave)
