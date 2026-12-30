"""Testes do parser de capítulos de dados/regulamento.md (Garantia 4)."""

from __future__ import annotations

from aurora.config import get_settings
from aurora.regulamento import RegulamentoIndex


def test_indexa_todos_os_14_capitulos() -> None:
    settings = get_settings()
    index = RegulamentoIndex(settings.dados_dir / "regulamento.md")
    caps = index.listar_capitulos()

    assert len(caps) == 14
    assert caps[0] == {"capitulo": "I", "titulo": "Disposições gerais"}
    assert caps[3] == {"capitulo": "IV", "titulo": "Piscina"}
    assert caps[-1] == {"capitulo": "XIV", "titulo": "Disposições finais"}


def test_ler_capitulo_piscina_nao_traz_outros_capitulos() -> None:
    settings = get_settings()
    index = RegulamentoIndex(settings.dados_dir / "regulamento.md")

    cap_por_romano = index.ler_capitulo("IV")
    cap_por_tema = index.ler_capitulo("piscina")
    assert cap_por_romano is not None
    assert cap_por_romano == cap_por_tema
    assert "9h às 20h" in cap_por_romano["conteudo"]
    assert "8h às 22h" in cap_por_romano["conteudo"]

    # Não deve conter trechos de capítulos de outros assuntos
    assert "Capítulo VIII: Animais" not in cap_por_romano["conteudo"]
    assert "Capítulo XI: Garagem" not in cap_por_romano["conteudo"]
    assert "óleo de cozinha" not in cap_por_romano["conteudo"]


def test_buscar_artigos_piscina_domingos() -> None:
    settings = get_settings()
    index = RegulamentoIndex(settings.dados_dir / "regulamento.md")

    resultados = index.buscar_artigos("Até que horas a piscina funciona aos domingos?")
    assert len(resultados) >= 1
    assert resultados[0]["capitulo"] == "IV"
    assert any("9h às 20h" in r["artigo"] for r in resultados)
