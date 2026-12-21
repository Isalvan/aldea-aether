"""Buscador de recuerdos por texto.

Un único buscador para todos los habitantes. Quien llama entrega solo los recuerdos
del dueño, de modo que nadie puede recuperar los de otro.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

from app.schemas import Memory

_STOPWORDS = frozenset(
    "a al algo ante aqui asi aun con como cual cuando de del desde donde dos e el ella "
    "en entre era es esa ese eso esta este esto fue ha han hay la las le les lo los mas "
    "me mi mis muy ni no nos o para pero por que quien se ser si sin sobre su sus te tu "
    "tus un una uno unos y ya yo aldea dia".split()
)

# Palabras que hablan de lo mismo, para encontrar «me quitó pan» al pensar en un robo
_TOPICS = {
    "robo": "robar robo roba robado quitar quito ladron hurto",
    "comer": "comida comer comio hambre pan racion alimento despensa fruta",
    "deber": "deber deuda debe prestar prestamo presto devolver devolvio devuelto promesa prometio prometer",
    "mandar": "alcalde alcaldia eleccion elecciones voto ley norma decreto",
    "construir": "construir construccion obra taberna granero ayuntamiento atalaya",
    "ayudar": "ayudar ayuda ayudo regalar regalo dio enseñar enseño",
    "negar": "negar nego negarse rechazar rechazo huelga",
}

_WORD = re.compile(r"[a-z0-9]+")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def _stem(word: str) -> str:
    # Raíz tosca pero suficiente: une plurales y conjugaciones cercanas
    return word[:5]


_TOPIC_OF = {
    _stem(_plain(word)): topic for topic, words in _TOPICS.items() for word in words.split()
}


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for word in _WORD.findall(_plain(text)):
        if len(word) < 3 or word in _STOPWORDS:
            continue
        stem = _stem(word)
        tokens.append(stem)
        topic = _TOPIC_OF.get(stem)
        if topic is not None:
            tokens.append(f"#{topic}")
    return tokens


def _text_scores(memories: list[Memory], query: str) -> list[float]:
    """BM25 normalizado entre 0 y 1."""
    terms = set(tokenize(query))
    docs = [Counter(tokenize(m.description)) for m in memories]
    if not terms or not docs:
        return [0.0] * len(memories)
    avg_len = sum(sum(d.values()) for d in docs) / len(docs) or 1.0
    scores = [0.0] * len(docs)
    for term in terms:
        containing = sum(1 for d in docs if term in d)
        if not containing:
            continue
        idf = math.log(1 + (len(docs) - containing + 0.5) / (containing + 0.5))
        for i, doc in enumerate(docs):
            freq = doc.get(term, 0)
            if freq:
                norm = 1.2 * (0.25 + 0.75 * sum(doc.values()) / avg_len)
                scores[i] += idf * freq * 2.2 / (freq + norm)
    top = max(scores)
    return [score / top for score in scores] if top > 0 else scores


def search_memories(
    memories: list[Memory],
    current_tick: int,
    limit: int,
    query: str = "",
    participants: set[str] | None = None,
) -> list[Memory]:
    """Ordena por parecido con la situación, importancia, actualidad y personas."""
    relevance = _text_scores(memories, query) if query else [0.0] * len(memories)

    def score(index: int) -> float:
        mem = memories[index]
        recency = 1.0 / (1.0 + max(0, current_tick - mem.tick) * 0.05)
        shared = 3.0 if participants and participants.intersection(mem.participants) else 0.0
        total = mem.importance * 0.6 + recency * 4.0 + shared + relevance[index] * 6.0
        # Una conclusión propia resume muchos hechos sueltos
        return total + (1.5 if mem.kind == "opinion" else 0.0)

    ranked = sorted(range(len(memories)), key=score, reverse=True)
    if not query:
        return [memories[i] for i in ranked[:limit]]

    # Con búsqueda, no gastar el poco espacio del modelo en repetir el mismo recuerdo
    seen: set[str] = set()
    result: list[Memory] = []
    for i in ranked:
        key = _plain(memories[i].description)
        if key in seen:
            continue
        seen.add(key)
        result.append(memories[i])
        if len(result) == limit:
            break
    return result
