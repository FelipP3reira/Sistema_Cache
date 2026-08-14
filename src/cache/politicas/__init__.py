"""Políticas de evicção — quem sai quando o cache enche."""

from cache.politicas.base import Politica
from cache.politicas.lfu import PoliticaLFU
from cache.politicas.lru import PoliticaLRU
from cache.politicas.ttl import PoliticaTTL

__all__ = ["Politica", "PoliticaLFU", "PoliticaLRU", "PoliticaTTL"]
