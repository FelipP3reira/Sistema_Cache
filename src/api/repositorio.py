"""Origem de dados simulada — o que o cache existe para proteger."""

import asyncio
from dataclasses import dataclass, field

# Latência artificial: sem ela, o efeito do cache não apareceria na demonstração.
LATENCIA_SEGUNDOS = 0.4


@dataclass
class Produto:
    id: int
    nome: str
    preco: float
    categoria: str

    def como_dicionario(self) -> dict[str, str | int | float]:
        return {"id": self.id, "nome": self.nome, "preco": self.preco, "categoria": self.categoria}


@dataclass
class RepositorioDeProdutos:
    """
    Banco de mentira, lento de propósito. Conta quantas vezes foi consultado —
    é esse número que prova se o cache está trabalhando.
    """

    consultas: int = 0
    escritas: int = 0
    _dados: dict[int, Produto] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self._dados:
            self._dados = {
                1: Produto(1, "Teclado mecânico", 349.90, "perifericos"),
                2: Produto(2, "Mouse sem fio", 129.90, "perifericos"),
                3: Produto(3, "Monitor 27 polegadas", 1499.00, "monitores"),
                4: Produto(4, "Cadeira ergonômica", 1899.00, "moveis"),
            }

    async def buscar(self, produto_id: int) -> Produto | None:
        self.consultas += 1
        await asyncio.sleep(LATENCIA_SEGUNDOS)
        return self._dados.get(produto_id)

    def categoria_de(self, produto_id: int) -> str | None:
        """
        Categoria sem custo, para montar a etiqueta do cache. Num sistema real
        seria uma coluna indexada ou já viria com a entidade; aqui é só leitura
        do dicionário, sem a latência artificial.
        """
        produto = self._dados.get(produto_id)
        return produto.categoria if produto else None

    async def salvar(self, produto: Produto) -> None:
        self.escritas += 1
        await asyncio.sleep(LATENCIA_SEGUNDOS)
        self._dados[produto.id] = produto

    def zerar_contadores(self) -> None:
        self.consultas = 0
        self.escritas = 0
