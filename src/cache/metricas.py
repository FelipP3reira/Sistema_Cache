"""Contadores de uso do cache."""

from dataclasses import asdict, dataclass, field


@dataclass
class Metricas:
    """
    Números crus do cache. As taxas são derivadas na leitura, não acumuladas —
    assim não há como um contador ficar fora de sincronia com o outro.
    """

    acertos: int = 0
    erros: int = 0
    evicoes: int = 0
    expiracoes: int = 0
    escritas: int = 0
    invalidacoes: int = 0
    # Acertos por camada, para enxergar se o L1 está fazendo o trabalho dele.
    acertos_por_camada: dict[str, int] = field(default_factory=dict)

    @property
    def total_leituras(self) -> int:
        return self.acertos + self.erros

    @property
    def taxa_de_acerto(self) -> float:
        """Hit rate entre 0 e 1. Sem leituras, é 0 — não é dividido por zero."""
        if self.total_leituras == 0:
            return 0.0
        return self.acertos / self.total_leituras

    @property
    def taxa_de_erro(self) -> float:
        return 1.0 - self.taxa_de_acerto if self.total_leituras else 0.0

    def registrar_acerto(self, camada: str | None = None) -> None:
        self.acertos += 1
        if camada is not None:
            self.acertos_por_camada[camada] = self.acertos_por_camada.get(camada, 0) + 1

    def registrar_erro(self) -> None:
        self.erros += 1

    def registrar_evicao(self) -> None:
        self.evicoes += 1

    def registrar_expiracao(self) -> None:
        self.expiracoes += 1

    def registrar_escrita(self) -> None:
        self.escritas += 1

    def registrar_invalidacao(self, quantidade: int = 1) -> None:
        self.invalidacoes += quantidade

    def como_dicionario(self) -> dict[str, float | int | dict[str, int]]:
        dados: dict[str, float | int | dict[str, int]] = dict(asdict(self))
        dados["total_leituras"] = self.total_leituras
        dados["taxa_de_acerto"] = round(self.taxa_de_acerto, 4)
        dados["taxa_de_erro"] = round(self.taxa_de_erro, 4)
        return dados

    def zerar(self) -> None:
        self.acertos = 0
        self.erros = 0
        self.evicoes = 0
        self.expiracoes = 0
        self.escritas = 0
        self.invalidacoes = 0
        self.acertos_por_camada.clear()
