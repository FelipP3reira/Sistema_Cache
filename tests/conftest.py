"""Ligações comuns aos testes que usam Redis."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from cache.camadas import CacheEmCamadas

REDIS_URL = os.getenv("REDIS_URL_TESTE", "redis://localhost:6385/1")


@pytest_asyncio.fixture
async def redis() -> AsyncIterator[Redis]:
    cliente = Redis.from_url(REDIS_URL)
    try:
        await cliente.ping()
    except Exception:
        pytest.skip("Redis indisponível — suba com `docker compose up -d`.")

    # Banco 1 é exclusivo dos testes; começar limpo evita interferência.
    await cliente.flushdb()
    yield cliente
    await cliente.flushdb()
    await cliente.aclose()


@pytest_asyncio.fixture
async def cache(redis: Redis) -> AsyncIterator[CacheEmCamadas]:
    camadas = CacheEmCamadas(redis, capacidade_local=32, ttl_padrao=30)
    await camadas.iniciar()
    yield camadas
    await camadas.parar()
