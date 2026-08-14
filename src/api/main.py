"""API que demonstra a biblioteca de cache num caso real."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from redis.asyncio import Redis

from api.repositorio import Produto, RepositorioDeProdutos
from cache.camadas import CacheEmCamadas

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6385")
POLITICA = os.getenv("POLITICA_CACHE", "lru")
CAPACIDADE = int(os.getenv("CAPACIDADE_CACHE", "128"))
TTL = float(os.getenv("TTL_CACHE", "30"))

repositorio = RepositorioDeProdutos()
estado: dict[str, Any] = {}


def chave_produto(produto_id: int) -> str:
    return f"produto:{produto_id}"


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    redis = Redis.from_url(REDIS_URL)
    cache = CacheEmCamadas(
        redis,
        capacidade_local=CAPACIDADE,
        politica=POLITICA,
        ttl_padrao=TTL,
    )
    await cache.iniciar()
    estado["redis"] = redis
    estado["cache"] = cache
    try:
        yield
    finally:
        await cache.parar()
        await redis.aclose()


app = FastAPI(
    title="Sistema de Cache",
    description="Biblioteca de cache com políticas trocáveis, duas camadas e anti-stampede.",
    lifespan=ciclo_de_vida,
)


def obter_cache() -> CacheEmCamadas:
    cache = estado.get("cache")
    if cache is None:
        raise HTTPException(status_code=503, detail="Cache indisponível.")
    return cache  # type: ignore[no-any-return]


class ProdutoEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    preco: float = Field(gt=0)
    categoria: str = Field(min_length=1, max_length=60)


@app.get("/saude")
async def saude() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/produtos/{produto_id}")
async def ler_produto(produto_id: int) -> dict[str, Any]:
    """
    **Cache-aside**: procura no cache; em falta, busca na origem e guarda.
    O single-flight garante uma consulta ao banco mesmo sob avalanche.
    """
    cache = obter_cache()

    async def buscar() -> dict[str, Any] | None:
        produto = await repositorio.buscar(produto_id)
        return produto.como_dicionario() if produto else None

    categoria = repositorio.categoria_de(produto_id) or "desconhecida"
    valor = await cache.obter_ou_calcular(
        chave_produto(produto_id),
        buscar,
        # A tag agrupa por categoria e permite invalidar o grupo inteiro.
        tags={f"categoria:{categoria}"},
    )

    if valor is None:
        raise HTTPException(status_code=404, detail="Produto não encontrado.")
    assert isinstance(valor, dict)
    return valor


@app.put("/produtos/{produto_id}")
async def gravar_produto(produto_id: int, entrada: ProdutoEntrada) -> dict[str, Any]:
    """
    **Write-through**: grava na origem e, só depois, no cache. O cache nunca
    guarda um valor que a origem recusou.
    """
    cache = obter_cache()
    produto = Produto(
        id=produto_id,
        nome=entrada.nome,
        preco=entrada.preco,
        categoria=entrada.categoria,
    )

    await cache.escrever(
        chave_produto(produto_id),
        produto.como_dicionario(),
        persistir=lambda: repositorio.salvar(produto),
        tags={f"categoria:{produto.categoria}"},
    )
    return produto.como_dicionario()


@app.delete("/cache/chaves/{chave}")
async def invalidar_chave(chave: str) -> dict[str, str]:
    await obter_cache().invalidar(chave)
    return {"invalidado": chave}


@app.delete("/cache/tags/{tag}")
async def invalidar_tag(tag: str) -> dict[str, int | str]:
    quantidade = await obter_cache().invalidar_por_tag(tag)
    return {"tag": tag, "chaves_removidas": quantidade}


@app.get("/cache/metricas")
async def metricas() -> dict[str, Any]:
    cache = obter_cache()
    return {
        "politica": cache.local.politica,
        "capacidade_local": cache.local.capacidade,
        "itens_no_l1": len(cache.local),
        "consultas_ao_banco": repositorio.consultas,
        "escritas_no_banco": repositorio.escritas,
        **cache.metricas.como_dicionario(),
    }


@app.post("/cache/limpar")
async def limpar() -> dict[str, str]:
    await obter_cache().limpar()
    repositorio.zerar_contadores()
    obter_cache().metricas.zerar()
    return {"status": "limpo"}
