"""Cache de duas camadas: promoção, coerência e estratégias."""

import asyncio
import contextlib

from redis.asyncio import Redis

from cache.camadas import CacheEmCamadas


async def test_guarda_nas_duas_camadas(cache: CacheEmCamadas) -> None:
    await cache.guardar("chave", {"valor": 1})

    assert cache.local.tem("chave")
    assert await cache.remoto.obter("chave") == {"valor": 1}


async def test_l2_promove_para_o_l1(cache: CacheEmCamadas) -> None:
    # Grava direto no Redis, como faria outra instância.
    await cache.remoto.guardar("so_no_redis", "valor")
    assert not cache.local.tem("so_no_redis")

    assert await cache.obter("so_no_redis") == "valor"

    # Depois da primeira leitura, a chave passa a viver no processo.
    assert cache.local.tem("so_no_redis")
    assert cache.metricas.acertos_por_camada.get("redis") == 1


async def test_cache_aside_consulta_a_origem_uma_vez(cache: CacheEmCamadas) -> None:
    consultas = 0

    async def buscar() -> str:
        nonlocal consultas
        consultas += 1
        await asyncio.sleep(0.05)
        return "do banco"

    valor = await cache.obter_ou_calcular("produto:1", buscar)
    assert valor == "do banco"

    # A segunda leitura já vem do cache.
    assert await cache.obter_ou_calcular("produto:1", buscar) == "do banco"
    assert consultas == 1


async def test_stampede_nas_camadas(cache: CacheEmCamadas) -> None:
    """Cem leituras concorrentes de uma chave fria = uma ida à origem."""
    consultas = 0

    async def buscar() -> str:
        nonlocal consultas
        consultas += 1
        await asyncio.sleep(0.05)
        return "valor"

    resultados = await asyncio.gather(
        *(cache.obter_ou_calcular("fria", buscar) for _ in range(100))
    )

    assert consultas == 1
    assert resultados == ["valor"] * 100


async def test_write_through_grava_na_origem_antes(cache: CacheEmCamadas) -> None:
    ordem: list[str] = []

    async def persistir() -> None:
        ordem.append("origem")

    await cache.escrever("produto:9", {"nome": "novo"}, persistir=persistir)
    ordem.append("cache")

    assert ordem == ["origem", "cache"]
    assert cache.local.tem("produto:9")
    assert await cache.remoto.obter("produto:9") == {"nome": "novo"}


async def test_write_through_nao_guarda_se_a_origem_falhar(cache: CacheEmCamadas) -> None:
    async def persistir() -> None:
        raise RuntimeError("banco recusou")

    with contextlib.suppress(RuntimeError):
        await cache.escrever("produto:erro", {"x": 1}, persistir=persistir)

    # O cache não pode ter um valor que a origem nunca aceitou.
    assert not cache.local.tem("produto:erro")
    assert await cache.remoto.obter("produto:erro") is None


async def test_invalidar_limpa_as_duas_camadas(cache: CacheEmCamadas) -> None:
    await cache.guardar("chave", "valor")

    await cache.invalidar("chave")

    assert not cache.local.tem("chave")
    assert await cache.remoto.obter("chave") is None


async def test_invalidar_por_tag_nas_duas_camadas(cache: CacheEmCamadas) -> None:
    await cache.guardar("p:1", "a", tags={"grupo"})
    await cache.guardar("p:2", "b", tags={"grupo"})
    await cache.guardar("p:3", "c", tags={"outro"})

    removidas = await cache.invalidar_por_tag("grupo")

    assert removidas == 2
    assert await cache.remoto.obter("p:1") is None
    assert await cache.remoto.obter("p:3") == "c"
    assert cache.local.chaves() == ["p:3"]


async def test_invalidacao_alcanca_outra_instancia(redis: Redis) -> None:
    """
    O ponto delicado das duas camadas: cada processo tem o próprio L1. Sem o
    aviso por pub/sub, a segunda instância continuaria servindo dado velho.
    """
    primeira = CacheEmCamadas(redis, id_instancia="A")
    segunda = CacheEmCamadas(redis, id_instancia="B")
    await primeira.iniciar()
    await segunda.iniciar()

    try:
        await primeira.guardar("compartilhada", "v1")
        # A segunda instância lê e passa a ter a própria cópia local.
        assert await segunda.obter("compartilhada") == "v1"
        assert segunda.local.tem("compartilhada")

        await primeira.invalidar("compartilhada")
        await asyncio.sleep(0.2)  # tempo de a mensagem chegar

        assert not segunda.local.tem("compartilhada")
    finally:
        await primeira.parar()
        await segunda.parar()


async def test_metricas_contam_acertos_por_camada(cache: CacheEmCamadas) -> None:
    await cache.guardar("chave", "valor")

    await cache.obter("chave")  # acerto no L1
    cache.local.invalidar("chave")
    await cache.obter("chave")  # acerto no L2
    await cache.obter("inexistente")  # erro

    assert cache.metricas.acertos == 2
    assert cache.metricas.erros == 1
    assert cache.metricas.acertos_por_camada == {"memoria": 1, "redis": 1}
