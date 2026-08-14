"""A API de demonstração, exercitando a biblioteca ponta a ponta."""

import asyncio
import os

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("REDIS_URL", "redis://localhost:6385/2")

from api.main import app, repositorio


@pytest.fixture(autouse=True)
def _zerar_repositorio() -> None:
    repositorio.zerar_contadores()


async def _cliente() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://teste")


async def test_saude() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        resposta = await cliente.get("/saude")

    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok"}


async def test_segunda_leitura_nao_consulta_o_banco() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        await cliente.post("/cache/limpar")

        primeira = await cliente.get("/produtos/1")
        segunda = await cliente.get("/produtos/1")

        metricas = (await cliente.get("/cache/metricas")).json()

    assert primeira.status_code == 200
    assert primeira.json()["nome"] == "Teclado mecânico"
    assert segunda.json() == primeira.json()
    # O banco foi consultado uma vez só.
    assert metricas["consultas_ao_banco"] == 1
    assert metricas["acertos"] >= 1


async def test_avalanche_de_requisicoes_gera_uma_consulta() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        await cliente.post("/cache/limpar")

        respostas = await asyncio.gather(
            *(cliente.get("/produtos/2") for _ in range(30))
        )
        metricas = (await cliente.get("/cache/metricas")).json()

    assert all(r.status_code == 200 for r in respostas)
    assert metricas["consultas_ao_banco"] == 1


async def test_produto_inexistente_devolve_404() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        await cliente.post("/cache/limpar")
        resposta = await cliente.get("/produtos/999")

    assert resposta.status_code == 404


async def test_write_through_atualiza_a_leitura_seguinte() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        await cliente.post("/cache/limpar")
        await cliente.get("/produtos/3")  # popula o cache

        await cliente.put(
            "/produtos/3",
            json={"nome": "Monitor 4K", "preco": 2199.0, "categoria": "monitores"},
        )
        depois = await cliente.get("/produtos/3")

    # A leitura seguinte já traz o valor novo, sem passar pelo banco.
    assert depois.json()["nome"] == "Monitor 4K"
    assert depois.json()["preco"] == 2199.0


async def test_invalidar_por_tag_forca_nova_consulta() -> None:
    async with app.router.lifespan_context(app), await _cliente() as cliente:
        await cliente.post("/cache/limpar")
        await cliente.get("/produtos/1")
        await cliente.get("/produtos/2")
        antes = (await cliente.get("/cache/metricas")).json()["consultas_ao_banco"]

        await cliente.delete("/cache/tags/categoria:perifericos")
        await cliente.get("/produtos/1")

        depois = (await cliente.get("/cache/metricas")).json()["consultas_ao_banco"]

    # Depois de invalidar o grupo, a leitura volta a bater no banco.
    assert antes == 2
    assert depois == 3
