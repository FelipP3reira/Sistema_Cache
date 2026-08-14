"""Biblioteca de cache: políticas trocáveis, duas camadas e anti-stampede."""

from cache.camadas import CacheEmCamadas
from cache.memoria import CacheEmMemoria, Entrada
from cache.metricas import Metricas
from cache.politicas.lfu import PoliticaLFU
from cache.politicas.lru import PoliticaLRU
from cache.politicas.ttl import PoliticaTTL
from cache.redis_camada import CacheRedis
from cache.single_flight import SingleFlight

__all__ = [
    "CacheEmCamadas",
    "CacheEmMemoria",
    "CacheRedis",
    "Entrada",
    "Metricas",
    "PoliticaLFU",
    "PoliticaLRU",
    "PoliticaTTL",
    "SingleFlight",
]
