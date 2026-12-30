"""Parser somente leitura por capítulos de dados/regulamento.md (Garantia 4)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

CHAPTER_HEADER_RE = re.compile(r"^##\s+Capítulo\s+([IVXLCDM]+):\s*(.+?)\s*$", re.MULTILINE)
ARTICLE_START_RE = re.compile(r"(?m)(?=^\*\*Art\.\s+\d+)")

ROMAN_TO_INT = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
    "X": 10,
    "XI": 11,
    "XII": 12,
    "XIII": 13,
    "XIV": 14,
}
INT_TO_ROMAN = {str(v): k for k, v in ROMAN_TO_INT.items()}

STOP_WORDS = {
    "a", "o", "as", "os", "um", "uma", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "ao", "aos", "para", "por", "com",
    "sem", "que", "qual", "quais", "como", "quando", "onde", "ate", "e",
    "ou", "se", "pode", "posso", "ser", "sao", "funciona", "horas", "hora",
    "sobre", "regra", "regras", "regulamento", "condominio", "morador",
}


def _normalizar(texto: str) -> str:
    sem_acento = "".join(
        ch for ch in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(ch)
    )
    return sem_acento.lower()


def _tokenizar(texto: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", _normalizar(texto))
    return {t for t in tokens if len(t) >= 3 and t not in STOP_WORDS}


@dataclass(frozen=True)
class Capitulo:
    numero: str
    titulo: str
    conteudo: str


class RegulamentoIndex:
    """Indexa dados/regulamento.md em capítulos e artigos para consulta sob demanda."""

    def __init__(self, regulamento_path: Path) -> None:
        self.regulamento_path = Path(regulamento_path)
        self._capitulos: list[Capitulo] = self._carregar()

    def _carregar(self) -> list[Capitulo]:
        texto = self.regulamento_path.read_text(encoding="utf-8")
        matches = list(CHAPTER_HEADER_RE.finditer(texto))
        capitulos: list[Capitulo] = []
        for idx, match in enumerate(matches):
            inicio = match.start()
            fim = matches[idx + 1].start() if idx + 1 < len(matches) else len(texto)
            numero = match.group(1).strip()
            titulo = match.group(2).strip()
            conteudo = texto[inicio:fim].strip()
            capitulos.append(Capitulo(numero=numero, titulo=titulo, conteudo=conteudo))
        return capitulos

    def listar_capitulos(self) -> list[dict[str, str]]:
        """Retorna apenas o sumário (número e título) dos capítulos."""
        return [{"capitulo": c.numero, "titulo": c.titulo} for c in self._capitulos]

    def ler_capitulo(self, referencia: str) -> dict[str, str] | None:
        """Retorna exclusivamente o capítulo solicitado (por número romano, arábico ou tema)."""
        if not referencia or not referencia.strip():
            return None
        limpa = _normalizar(referencia).replace("capitulo", "").strip()
        romano = INT_TO_ROMAN.get(limpa, limpa.upper())

        for cap in self._capitulos:
            if cap.numero == romano:
                return {
                    "capitulo": cap.numero,
                    "titulo": cap.titulo,
                    "conteudo": cap.conteudo,
                }

        # Match por título normalizado
        candidatos = [
            cap
            for cap in self._capitulos
            if limpa in _normalizar(cap.titulo) or _normalizar(cap.titulo) in limpa
        ]
        if len(candidatos) == 1:
            cap = candidatos[0]
            return {
                "capitulo": cap.numero,
                "titulo": cap.titulo,
                "conteudo": cap.conteudo,
            }
        return None

    def buscar_artigos(self, consulta: str, limite: int = 4) -> list[dict[str, str]]:
        """Busca artigos relevantes sem carregar capítulos não relacionados."""
        termos = _tokenizar(consulta)
        if not termos:
            return []

        ranqueados: list[tuple[int, dict[str, str]]] = []
        for cap in self._capitulos:
            tokens_titulo = _tokenizar(cap.titulo)
            bonus_titulo = 3 * len(termos & tokens_titulo)

            blocos = [b.strip() for b in ARTICLE_START_RE.split(cap.conteudo) if b.strip().startswith("**Art.")]
            for bloco in blocos:
                tokens_artigo = _tokenizar(bloco)
                score = len(termos & tokens_artigo) + bonus_titulo
                if score > 0:
                    ranqueados.append(
                        (
                            score,
                            {
                                "capitulo": cap.numero,
                                "titulo": cap.titulo,
                                "artigo": bloco,
                            },
                        )
                    )

        ranqueados.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in ranqueados[:limite]]
