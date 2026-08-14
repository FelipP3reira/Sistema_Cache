# Sistema de Cache

Biblioteca de cache escrita do zero: políticas de evicção trocáveis, duas
camadas com invalidação coerente e proteção contra *cache stampede*. A ideia é
**entender o mecanismo** — não plugar um Redis e seguir a vida.

Uma API em FastAPI acompanha a biblioteca para mostrar as duas estratégias
(cache-aside e write-through) funcionando sobre um "banco" lento de propósito.

## Stack

- **Python + FastAPI** (assíncrono)
- **Redis** como segunda camada
- **pytest** para os testes, **ruff** e **mypy** (modo estrito) para o resto

## Como rodar

```bash
docker compose up -d                      # Redis na 6385
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"
.venv/Scripts/uvicorn --app-dir src api.main:app --reload --port 8010
```

```bash
.venv/Scripts/pytest                      # a suíte usa o Redis do compose
```

A documentação interativa fica em `http://localhost:8010/docs`.

## Vendo o cache trabalhar

```bash
curl localhost:8010/produtos/1     # ~400 ms — foi ao "banco"
curl localhost:8010/produtos/1     # instantâneo — veio do cache
curl localhost:8010/cache/metricas # taxa de acerto, evicções, consultas ao banco
```

Trocar a política é uma variável de ambiente: `POLITICA_CACHE=lfu`.

## As políticas — e quando cada uma ganha

| Política | Descarta | Custo | Ganha quando… |
| --- | --- | --- | --- |
| **LRU** | Quem não é lido há mais tempo | O(1) | O acesso é **temporal**: o que foi usado agora tende a ser usado de novo. É o padrão certo para a maioria dos casos. |
| **LFU** | Quem é menos lido | O(1) | Existe um **núcleo popular estável**: poucos itens respondem pela maior parte do tráfego, e a ordem de chegada engana. |
| **TTL** | Quem já venceu (senão, o mais antigo) | O(n) na pior evicção | O dado tem **prazo de validade real** — cotação, sessão, token. Correção importa mais que taxa de acerto. |

**Onde o LRU perde.** Uma varredura — um relatório que lê dez mil registros uma
única vez — expulsa todo o conteúdo popular do cache. O LRU não distingue "usei
agora porque importa" de "usei agora por acaso".

**Onde o LFU perde.** Um item que foi campeão no mês passado acumula frequência
alta e **não sai mais**, mesmo sem ninguém acessá-lo hoje. É o problema da
poluição por histórico: sem envelhecimento do contador, o LFU fica preso ao
passado. (Um LFU de produção costuma usar *aging* ou a variação TinyLFU; aqui a
implementação é a clássica, de propósito, para o efeito ficar visível.)

**Onde o TTL perde.** Ele não olha popularidade nenhuma. Se nada venceu, cai
para FIFO e pode descartar justamente o item mais requisitado.

### Sobre a implementação do LFU

A versão ingênua varre o cache atrás do menor contador — O(n) a cada evicção.
Aqui há **baldes por frequência** mais o rastreio da frequência mínima, o que
deixa toda operação em O(1). O desempate entre chaves de mesma frequência é o
LRU: entre os igualmente impopulares, sai o mais antigo.

O erro clássico está em não atualizar a frequência mínima quando um balde
esvazia — o cache passa a escolher a vítima errada, silenciosamente. Há um teste
só para isso.

## Decisões

**A política não guarda valores.** Ela só mantém a ordem/frequência e responde
"quem sai agora". O armazenamento é do cache. É isso que permite trocar LRU por
LFU sem tocar numa linha do cache.

**O TTL é preguiçoso.** Uma entrada vencida continua ocupando espaço até ser
lida ou virar vítima. Varrer o cache atrás de vencidos custa mais do que vale — e
a política de TTL já prefere descartá-los. Quem quiser pagar a limpeza fora da
hora da leitura tem o `remover_expiradas()`.

**Duas camadas, uma verdade.** L1 na memória do processo, L2 no Redis. O
problema difícil não é ler — é **invalidar**: cada processo tem o próprio L1, e
apagar do Redis não derruba a cópia local dos outros. A invalidação viaja por um
canal de pub/sub; quem originou o aviso ignora a própria mensagem.

**Single-flight, não lock.** Sob avalanche, as chamadas concorrentes
**compartilham a mesma tarefa** em vez de entrar em fila. Com lock, cada uma
entraria por vez e repetiria a busca; aqui todas leem o mesmo valor, produzido
uma única vez.

**O L1 fica fora do voo; o L2 dentro.** Consultar a memória local é barato e o
caso comum não deve esperar por trava. Mas o L2 precisa estar **dentro** do
single-flight — senão mil requisições simultâneas fariam mil consultas ao Redis
antes de uma só ir ao banco. Protegeríamos a origem e afogaríamos o cache. Isto
não é teoria: o teste de stampede pegou exatamente esse bug, com o pool de
conexões estourando, e o desenho mudou por causa dele.

**Write-through grava na origem primeiro.** Se a persistência falhar, o cache
não fica com um valor que o banco nunca aceitou — a garantia que separa esta
estratégia da write-behind.

**JSON, não pickle.** Os valores no Redis são legíveis no `redis-cli` e não
carregam o risco de desserializar objeto arbitrário.

**Tags são conjuntos no Redis.** `tag:<nome>` lista as chaves do grupo, então
invalidar por tag não exige varrer o keyspace — o `KEYS` é justamente o que não
se deve fazer em produção.

## Métricas

`GET /cache/metricas` devolve acertos, erros, taxa de acerto, evicções,
expirações, invalidações e **acertos por camada** — este último mostra se o L1
está fazendo o trabalho dele ou se todo acerto está custando uma ida ao Redis.

## Testes

```
42 testes
├── políticas de evicção (16) — LRU, LFU e TTL, incluindo o caso da frequência
│                               mínima e o desempate entre iguais
├── stampede (4)              — 50 chamadas simultâneas viram uma; erro chega a
│                               todos; chaves distintas não se bloqueiam
├── tags (6)                  — invalidação por grupo, troca de tags, evicção
│                               não deixando rastro no índice
├── duas camadas (10)         — promoção L2→L1, coerência entre instâncias,
│                               write-through com falha na origem
└── API (6)                   — cache-aside, avalanche, invalidação por tag
```

## O que fica de fora

- **Lock distribuído**: o single-flight aqui é por processo. Com várias
  instâncias, cada uma faz uma ida à origem — melhor que mil, mas não uma só.
  Um lock no Redis (`SET NX` com dono e expiração) resolveria.
- **Serialização de objetos ricos**: só o que vira JSON.
- **Envelhecimento no LFU** (*aging* / TinyLFU) e **evicção por memória** (hoje
  o limite é por quantidade de itens, não por bytes).
- **Refresh-ahead**: renovar a chave popular antes de expirar, em vez de esperar
  a primeira falta.
