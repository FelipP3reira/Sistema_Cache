"""Invalidação por chave e por etiqueta, no cache local."""

from cache.memoria import CacheEmMemoria


def test_invalidar_uma_chave() -> None:
    cache = CacheEmMemoria(capacidade=10)
    cache.guardar("a", 1)

    assert cache.invalidar("a") is True
    assert cache.obter("a") is None
    # Invalidar de novo não quebra nem mente sobre o resultado.
    assert cache.invalidar("a") is False


def test_invalidar_um_grupo_pela_tag() -> None:
    cache = CacheEmMemoria(capacidade=10)
    cache.guardar("produto:1", "teclado", tags={"categoria:perifericos"})
    cache.guardar("produto:2", "mouse", tags={"categoria:perifericos"})
    cache.guardar("produto:3", "monitor", tags={"categoria:monitores"})

    removidas = cache.invalidar_por_tag("categoria:perifericos")

    assert removidas == 2
    assert cache.chaves() == ["produto:3"]


def test_uma_chave_pode_ter_varias_tags() -> None:
    cache = CacheEmMemoria(capacidade=10)
    cache.guardar("produto:1", "teclado", tags={"categoria:perifericos", "promocao"})

    assert cache.invalidar_por_tag("promocao") == 1
    assert cache.obter("produto:1") is None


def test_sobrescrever_troca_as_tags_antigas() -> None:
    cache = CacheEmMemoria(capacidade=10)
    cache.guardar("produto:1", "teclado", tags={"promocao"})
    cache.guardar("produto:1", "teclado", tags={"categoria:perifericos"})

    # A etiqueta antiga não vale mais: invalidar por ela não atinge a chave.
    assert cache.invalidar_por_tag("promocao") == 0
    assert cache.obter("produto:1") == "teclado"
    assert cache.invalidar_por_tag("categoria:perifericos") == 1


def test_tag_inexistente_nao_remove_nada() -> None:
    cache = CacheEmMemoria(capacidade=10)
    cache.guardar("a", 1, tags={"x"})

    assert cache.invalidar_por_tag("y") == 0
    assert cache.obter("a") == 1


def test_evicao_desfaz_o_vinculo_da_tag() -> None:
    """Uma chave descartada não pode deixar rastro no índice de tags."""
    cache = CacheEmMemoria(capacidade=1, politica="lru")
    cache.guardar("a", 1, tags={"grupo"})
    cache.guardar("b", 2, tags={"grupo"})  # evita "a"

    assert cache.invalidar_por_tag("grupo") == 1
    assert cache.chaves() == []
