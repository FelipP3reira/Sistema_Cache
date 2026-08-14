"""Testes das políticas de evicção — onde os bugs de cache moram."""

import time

import pytest

from cache.memoria import CacheEmMemoria
from cache.politicas.lfu import PoliticaLFU


class TestLRU:
    def test_descarta_o_menos_recente(self) -> None:
        cache = CacheEmMemoria(capacidade=3, politica="lru")
        cache.guardar("a", 1)
        cache.guardar("b", 2)
        cache.guardar("c", 3)

        # "a" é o mais antigo e ninguém o tocou.
        cache.guardar("d", 4)

        assert sorted(cache.chaves()) == ["b", "c", "d"]
        assert cache.metricas.evicoes == 1

    def test_ler_salva_a_chave_do_descarte(self) -> None:
        cache = CacheEmMemoria(capacidade=3, politica="lru")
        cache.guardar("a", 1)
        cache.guardar("b", 2)
        cache.guardar("c", 3)

        # Ao ler "a", ele deixa de ser o mais antigo — "b" assume o posto.
        assert cache.obter("a") == 1
        cache.guardar("d", 4)

        assert sorted(cache.chaves()) == ["a", "c", "d"]

    def test_sobrescrever_conta_como_uso(self) -> None:
        cache = CacheEmMemoria(capacidade=2, politica="lru")
        cache.guardar("a", 1)
        cache.guardar("b", 2)
        cache.guardar("a", 10)  # renova "a"

        cache.guardar("c", 3)

        assert sorted(cache.chaves()) == ["a", "c"]
        assert cache.obter("a") == 10


class TestLFU:
    def test_descarta_o_menos_frequente(self) -> None:
        cache = CacheEmMemoria(capacidade=3, politica="lfu")
        cache.guardar("a", 1)
        cache.guardar("b", 2)
        cache.guardar("c", 3)

        # "a" e "b" ganham uso; "c" fica com a frequência mais baixa.
        for _ in range(3):
            cache.obter("a")
        cache.obter("b")

        cache.guardar("d", 4)

        assert "c" not in cache.chaves()
        assert sorted(cache.chaves()) == ["a", "b", "d"]

    def test_frequencia_vence_a_recencia(self) -> None:
        """A diferença que separa LFU de LRU."""
        cache = CacheEmMemoria(capacidade=2, politica="lfu")
        cache.guardar("popular", 1)
        for _ in range(5):
            cache.obter("popular")

        cache.guardar("nova", 2)  # frequência 1
        cache.guardar("outra", 3)  # força evicção

        # No LRU sairia "popular" (lido há mais tempo). No LFU, sai "nova".
        assert "popular" in cache.chaves()
        assert "nova" not in cache.chaves()

    def test_desempate_entre_iguais_e_por_antiguidade(self) -> None:
        cache = CacheEmMemoria(capacidade=2, politica="lfu")
        cache.guardar("primeira", 1)
        cache.guardar("segunda", 2)
        # Ambas com frequência 1: sai a que entrou antes.

        cache.guardar("terceira", 3)

        assert "primeira" not in cache.chaves()
        assert sorted(cache.chaves()) == ["segunda", "terceira"]

    def test_frequencia_minima_acompanha_as_promocoes(self) -> None:
        """
        O erro clássico do LFU O(1): não atualizar a frequência mínima quando o
        balde esvazia, e passar a escolher a vítima errada.
        """
        politica = PoliticaLFU()
        politica.registrar_insercao("a")
        politica.registrar_insercao("b")

        politica.registrar_acesso("a")  # a=2, b=1
        assert politica.escolher_vitima() == "b"

        politica.registrar_acesso("b")  # a=2, b=2
        politica.registrar_acesso("b")  # b=3
        assert politica.escolher_vitima() == "a"

    def test_remocao_externa_recalcula_o_minimo(self) -> None:
        politica = PoliticaLFU()
        politica.registrar_insercao("a")
        politica.registrar_insercao("b")
        politica.registrar_acesso("b")  # a=1, b=2

        politica.remover("a")  # some o único do balde mínimo

        assert politica.escolher_vitima() == "b"
        assert politica.frequencia_de("a") == 0


class TestTTL:
    def test_entrada_vencida_nao_e_servida(self) -> None:
        cache = CacheEmMemoria(capacidade=10, politica="ttl")
        cache.guardar("efemera", "valor", ttl=0.05)

        assert cache.obter("efemera") == "valor"
        time.sleep(0.08)

        assert cache.obter("efemera") is None
        assert cache.metricas.expiracoes == 1

    def test_prefere_descartar_o_que_ja_venceu(self) -> None:
        cache = CacheEmMemoria(capacidade=2, politica="ttl")
        cache.guardar("vencida", 1, ttl=0.05)
        cache.guardar("valida", 2, ttl=60)

        time.sleep(0.08)
        cache.guardar("nova", 3)

        # A vencida é lixo; a válida sobrevive mesmo sendo mais antiga.
        assert "vencida" not in cache.chaves()
        assert sorted(cache.chaves()) == ["nova", "valida"]

    def test_sem_vencidas_cai_para_fifo(self) -> None:
        cache = CacheEmMemoria(capacidade=2, politica="ttl")
        cache.guardar("primeira", 1, ttl=60)
        cache.guardar("segunda", 2, ttl=60)
        cache.obter("primeira")  # ler não renova o prazo

        cache.guardar("terceira", 3, ttl=60)

        assert "primeira" not in cache.chaves()

    def test_varredura_ativa_remove_todas_as_vencidas(self) -> None:
        cache = CacheEmMemoria(capacidade=10, politica="ttl")
        cache.guardar("a", 1, ttl=0.05)
        cache.guardar("b", 2, ttl=0.05)
        cache.guardar("c", 3, ttl=60)

        time.sleep(0.08)
        removidas = cache.remover_expiradas()

        assert removidas == 2
        assert cache.chaves() == ["c"]


class TestCacheGeral:
    def test_capacidade_invalida_e_recusada(self) -> None:
        with pytest.raises(ValueError):
            CacheEmMemoria(capacidade=0)

    def test_politica_desconhecida_e_recusada(self) -> None:
        with pytest.raises(ValueError):
            CacheEmMemoria(politica="aleatoria")

    def test_nunca_passa_da_capacidade(self) -> None:
        cache = CacheEmMemoria(capacidade=5, politica="lru")
        for i in range(50):
            cache.guardar(f"chave-{i}", i)

        assert len(cache) == 5
        assert cache.metricas.evicoes == 45

    def test_metricas_de_acerto_e_erro(self) -> None:
        cache = CacheEmMemoria(capacidade=10)
        cache.guardar("a", 1)

        cache.obter("a")
        cache.obter("a")
        cache.obter("inexistente")

        assert cache.metricas.acertos == 2
        assert cache.metricas.erros == 1
        assert cache.metricas.taxa_de_acerto == pytest.approx(2 / 3)
