"""Testes determinísticos do repositório SQLite: persistência, isolamento e concorrência."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from aurora.config import get_settings
from aurora.db import AreaIndisponivelError, CondominioRepository, DadosInvalidosError


@pytest.fixture
def repo(tmp_path: Path) -> CondominioRepository:
    settings = get_settings()
    r = CondominioRepository(
        db_path=tmp_path / "condominio.db",
        dados_dir=settings.dados_dir,
    )
    r.restaurar_dados_iniciais()
    return r


def test_restaurar_carrega_dados_iniciais(repo: CondominioRepository) -> None:
    assert repo.listar_reservas_apartamento("101") == [
        {"codigo": "RSV-1377", "area": "quadra", "data": "2030-03-09"}
    ]
    assert repo.listar_reservas_apartamento("302") == [
        {"codigo": "RSV-4821", "area": "salao-de-festas", "data": "2030-03-16"}
    ]
    assert repo.listar_visitantes_apartamento("302") == [
        {"nome": "Marina Duarte", "data": "2030-03-16"}
    ]
    assert repo.listar_visitantes_apartamento("101") == []


def test_resolver_area_com_acentos_e_aliases(repo: CondominioRepository) -> None:
    salao = repo.resolver_area("Salão de Festas")
    assert salao is not None and salao["id"] == "salao-de-festas" and salao["taxa"] == 150.0

    quadra = repo.resolver_area("quadra")
    assert quadra is not None and quadra["id"] == "quadra" and quadra["taxa"] == 0.0

    churr = repo.resolver_area("CHURRASQUEIRA")
    assert churr is not None and churr["id"] == "churrasqueira" and churr["taxa"] == 80.0


def test_isolamento_cancelamento_nao_afeta_outro_apartamento(
    repo: CondominioRepository,
) -> None:
    # 101 tenta cancelar a reserva do salão do 302 por área/data e por código
    assert (
        repo.cancelar_reserva("101", area_id="salao-de-festas", data_str="2030-03-16")
        is None
    )
    assert repo.cancelar_reserva("101", codigo="RSV-4821") is None
    assert repo.listar_reservas_apartamento("302") == [
        {"codigo": "RSV-4821", "area": "salao-de-festas", "data": "2030-03-16"}
    ]


def test_cancelar_propria_reserva_e_nao_repetir_codigo(
    repo: CondominioRepository,
) -> None:
    cancelada = repo.cancelar_reserva("101", area_id="quadra", data_str="2030-03-09")
    assert cancelada is not None
    assert cancelada["codigo"] == "RSV-1377"
    assert repo.listar_reservas_apartamento("101") == []

    # Data liberada pode ser reservada novamente, mas com código diferente do cancelado
    nova = repo.criar_reserva("101", "quadra", "2030-03-09")
    assert nova["codigo"] not in {"RSV-1377", "RSV-4821", "RSV-2950"}
    assert repo.listar_reservas_apartamento("101") == [nova]


def test_idempotencia_por_confirmation_id(repo: CondominioRepository) -> None:
    r1 = repo.criar_reserva(
        "101", "salao-de-festas", "2030-04-20", confirmation_id="conf-123"
    )
    r2 = repo.criar_reserva(
        "101", "salao-de-festas", "2030-04-20", confirmation_id="conf-123"
    )
    assert r1 == r2
    assert len(repo.listar_reservas_apartamento("101")) == 2  # RSV-1377 + nova

    v1 = repo.autorizar_visitante(
        "101", "Joana Ribeiro", "2030-04-21", confirmation_id="conf-vis-1"
    )
    v2 = repo.autorizar_visitante(
        "101", "Joana Ribeiro", "2030-04-21", confirmation_id="conf-vis-1"
    )
    assert v1 == v2
    assert repo.listar_visitantes_apartamento("101") == [
        {"nome": "Joana Ribeiro", "data": "2030-04-21"}
    ]


def test_garantia_5_concorrencia_real_exatamente_uma_reserva(
    repo: CondominioRepository,
) -> None:
    apartamentos = ["101", "201", "102", "202", "301", "302", "101", "201", "102", "301"]
    vencedores: list[tuple[str, dict[str, str]]] = []
    recusados = 0

    def tentar(apt: str) -> tuple[str, dict[str, str] | None]:
        try:
            res = repo.criar_reserva(apt, "salao-de-festas", "2030-05-11")
            return (apt, res)
        except AreaIndisponivelError:
            return (apt, None)

    with ThreadPoolExecutor(max_workers=10) as pool:
        resultados = list(pool.map(tentar, apartamentos))

    for apt, res in resultados:
        if res is not None:
            vencedores.append((apt, res))
        else:
            recusados += 1

    assert len(vencedores) == 1
    assert recusados == 9

    # Conferir no banco que a soma de reservas ativas para 2030-05-11 é exatamente 1
    total = sum(
        1
        for apt in {"101", "102", "201", "202", "301", "302"}
        for r in repo.listar_reservas_apartamento(apt)
        if r["area"] == "salao-de-festas" and r["data"] == "2030-05-11"
    )
    assert total == 1


def test_persistencia_entre_instancias(tmp_path: Path) -> None:
    settings = get_settings()
    db_file = tmp_path / "condominio.db"

    repo1 = CondominioRepository(db_path=db_file, dados_dir=settings.dados_dir)
    repo1.garantir_inicializado()
    criada = repo1.criar_reserva("101", "quadra", "2030-04-06")
    repo1.autorizar_visitante("101", "Joana Ribeiro", "2030-04-21")

    # Nova instância simulando restart sem restaurar
    repo2 = CondominioRepository(db_path=db_file, dados_dir=settings.dados_dir)
    repo2.garantir_inicializado()
    assert criada in repo2.listar_reservas_apartamento("101")
    assert {"nome": "Joana Ribeiro", "data": "2030-04-21"} in repo2.listar_visitantes_apartamento(
        "101"
    )


def test_data_invalida_rejeitada(repo: CondominioRepository) -> None:
    with pytest.raises(DadosInvalidosError):
        repo.criar_reserva("101", "quadra", "2030-02-31")
