"""Testes do single-flight — a proteção contra cache stampede."""

import asyncio

from cache.single_flight import SingleFlight


async def test_chamadas_simultaneas_viram_uma_so() -> None:
    single = SingleFlight()
    execucoes = 0

    async def buscar() -> str:
        nonlocal execucoes
        execucoes += 1
        await asyncio.sleep(0.05)  # simula a ida ao banco
        return "valor"

    # Cinquenta requisições para a mesma chave, ao mesmo tempo.
    resultados = await asyncio.gather(*(single.executar("mesma", buscar) for _ in range(50)))

    assert execucoes == 1
    assert resultados == ["valor"] * 50


async def test_chaves_diferentes_nao_se_bloqueiam() -> None:
    single = SingleFlight()
    execucoes = 0

    async def buscar() -> str:
        nonlocal execucoes
        execucoes += 1
        await asyncio.sleep(0.02)
        return "ok"

    await asyncio.gather(*(single.executar(f"chave-{i}", buscar) for i in range(10)))

    # Chaves distintas são trabalhos distintos: todas rodam.
    assert execucoes == 10


async def test_a_chave_libera_depois_de_terminar() -> None:
    single = SingleFlight()
    execucoes = 0

    async def buscar() -> int:
        nonlocal execucoes
        execucoes += 1
        return execucoes

    primeira = await single.executar("chave", buscar)
    segunda = await single.executar("chave", buscar)

    # Chamadas em sequência (não concorrentes) executam de novo — o
    # single-flight colapsa simultâneas, não faz cache.
    assert (primeira, segunda) == (1, 2)
    assert single.em_voo == 0


async def test_erro_chega_a_todos_os_que_esperam() -> None:
    single = SingleFlight()
    tentativas = 0

    async def falhar() -> str:
        nonlocal tentativas
        tentativas += 1
        await asyncio.sleep(0.02)
        raise RuntimeError("origem fora do ar")

    resultados = await asyncio.gather(
        *(single.executar("chave", falhar) for _ in range(5)),
        return_exceptions=True,
    )

    # Uma tentativa só, e a falha é propagada a todos — ninguém fica pendurado.
    assert tentativas == 1
    assert all(isinstance(r, RuntimeError) for r in resultados)
    # E a chave é liberada para uma nova tentativa depois do erro.
    assert single.em_voo == 0
