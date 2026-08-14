"""Single-flight: uma chamada por chave, mesmo sob avalanche."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import TypeVar

T = TypeVar("T")


class SingleFlight:
    """
    Colapsa chamadas concorrentes para a mesma chave numa só.

    O problema: uma chave popular expira e mil requisições chegam juntas. Sem
    proteção, as mil vão ao banco ao mesmo tempo — é o *cache stampede*, e é
    assim que um cache derruba a origem que deveria proteger.

    A solução aqui é guardar a `Task` em andamento por chave: a primeira
    chamada executa, as demais aguardam **o mesmo resultado**. Quem chega
    depois não repete o trabalho, só espera.

    Compartilhar a Task (em vez de um lock) importa: com lock, as outras
    entrariam em sequência e cada uma faria a busca de novo. Aqui todas leem o
    mesmo valor produzido uma única vez.
    """

    def __init__(self) -> None:
        self._em_voo: dict[str, asyncio.Task[object]] = {}
        # Protege o dicionário; o trabalho em si roda fora dele.
        self._trava = asyncio.Lock()

    async def executar(self, chave: str, funcao: Callable[[], Coroutine[object, object, T]]) -> T:
        async with self._trava:
            existente = self._em_voo.get(chave)
            if existente is None:
                tarefa: asyncio.Task[object] = asyncio.create_task(funcao())
                self._em_voo[chave] = tarefa
                nova = True
            else:
                tarefa = existente
                nova = False

        try:
            # `shield` evita que o cancelamento de um dos que esperam mate a
            # tarefa compartilhada e deixe os outros sem resposta.
            resultado = await asyncio.shield(tarefa)
        finally:
            if nova:
                async with self._trava:
                    # Só quem criou limpa — e só se ainda for a mesma tarefa.
                    if self._em_voo.get(chave) is tarefa:
                        del self._em_voo[chave]

        return resultado  # type: ignore[return-value]

    @property
    def em_voo(self) -> int:
        """Quantas buscas estão acontecendo agora — visível nas métricas."""
        return len(self._em_voo)
