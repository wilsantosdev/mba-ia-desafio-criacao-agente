"""Repositório SQLite para os dados do condomínio (Garantias 2, 3 e 5)."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
import uuid
from datetime import date
from pathlib import Path
from typing import Any


class AreaIndisponivelError(Exception):
    """Levantada quando já existe reserva ativa para a mesma área e data."""


class DadosInvalidosError(Exception):
    """Levantada quando algum parâmetro de domínio é inválido."""


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS apartamentos (
    numero TEXT PRIMARY KEY,
    morador TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS areas (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    taxa REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS reservas (
    codigo TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL REFERENCES apartamentos(numero),
    area TEXT NOT NULL REFERENCES areas(id),
    data TEXT NOT NULL,
    ativa INTEGER NOT NULL DEFAULT 1,
    confirmation_id TEXT UNIQUE,
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_reserva_ativa_area_data
    ON reservas(area, data)
    WHERE ativa = 1;

CREATE TABLE IF NOT EXISTS visitantes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    apartamento TEXT NOT NULL REFERENCES apartamentos(numero),
    nome TEXT NOT NULL,
    data TEXT NOT NULL,
    confirmation_id TEXT UNIQUE,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def _normalizar_texto(valor: str) -> str:
    sem_acento = "".join(
        ch for ch in unicodedata.normalize("NFKD", valor) if not unicodedata.combining(ch)
    )
    return " ".join(sem_acento.lower().replace("_", " ").replace("-", " ").split())


def validar_data_iso(data_str: str) -> str:
    texto = data_str.strip()
    try:
        parsed = date.fromisoformat(texto)
    except ValueError as exc:
        raise DadosInvalidosError(
            f"Data inválida: '{data_str}'. Use o formato AAAA-MM-DD."
        ) from exc
    return parsed.isoformat()


class CondominioRepository:
    """Persistência transacional em SQLite com WAL e exclusividade no instante da gravação."""

    def __init__(self, db_path: Path, dados_dir: Path) -> None:
        self.db_path = Path(db_path)
        self.dados_dir = Path(dados_dir)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def garantir_inicializado(self) -> None:
        if not self.db_path.exists():
            self.restaurar_dados_iniciais()
            return
        with self._connect() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='apartamentos'"
            ).fetchone()
            if row is None:
                self.restaurar_dados_iniciais()

    def restaurar_dados_iniciais(self) -> None:
        apartamentos = json.loads(
            (self.dados_dir / "apartamentos.json").read_text(encoding="utf-8")
        )
        areas = json.loads((self.dados_dir / "areas.json").read_text(encoding="utf-8"))
        reservas = json.loads(
            (self.dados_dir / "reservas.json").read_text(encoding="utf-8")
        )
        visitantes = json.loads(
            (self.dados_dir / "visitantes.json").read_text(encoding="utf-8")
        )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("DROP TABLE IF EXISTS visitantes;")
            conn.execute("DROP TABLE IF EXISTS reservas;")
            conn.execute("DROP TABLE IF EXISTS areas;")
            conn.execute("DROP TABLE IF EXISTS apartamentos;")
            for stmt in SCHEMA_SQL.strip().split(";"):
                sql = stmt.strip()
                if sql:
                    conn.execute(sql)

            conn.executemany(
                "INSERT INTO apartamentos (numero, morador) VALUES (?, ?);",
                [(item["numero"], item["morador"]) for item in apartamentos],
            )
            conn.executemany(
                "INSERT INTO areas (id, nome, taxa) VALUES (?, ?, ?);",
                [(item["id"], item["nome"], float(item["taxa"])) for item in areas],
            )
            conn.executemany(
                "INSERT INTO reservas (codigo, apartamento, area, data, ativa) VALUES (?, ?, ?, ?, 1);",
                [
                    (item["codigo"], item["apartamento"], item["area"], item["data"])
                    for item in reservas
                ],
            )
            conn.executemany(
                "INSERT INTO visitantes (apartamento, nome, data) VALUES (?, ?, ?);",
                [(item["apartamento"], item["nome"], item["data"]) for item in visitantes],
            )
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def apartamento_existe(self, numero: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM apartamentos WHERE numero = ? LIMIT 1;",
                (numero,),
            ).fetchone()
            return row is not None

    def obter_apartamento(self, numero: str) -> dict[str, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT numero, morador FROM apartamentos WHERE numero = ? LIMIT 1;",
                (numero,),
            ).fetchone()
            return dict(row) if row else None

    def listar_areas(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, nome, taxa FROM areas ORDER BY id;"
            ).fetchall()
            return [
                {"id": r["id"], "nome": r["nome"], "taxa": float(r["taxa"])}
                for r in rows
            ]

    def resolver_area(self, area_input: str) -> dict[str, Any] | None:
        if not area_input or not area_input.strip():
            return None
        alvo = _normalizar_texto(area_input)
        areas = self.listar_areas()

        # Match exato em id ou nome normalizado
        for area in areas:
            if alvo in {_normalizar_texto(area["id"]), _normalizar_texto(area["nome"])}:
                return area

        # Match parcial inequívoco (ex.: "salao", "quadra", "churrasqueira")
        candidatos = [
            area
            for area in areas
            if alvo in _normalizar_texto(area["nome"])
            or _normalizar_texto(area["id"]) in alvo
            or alvo in _normalizar_texto(area["id"])
        ]
        if len(candidatos) == 1:
            return candidatos[0]
        return None

    def verificar_disponibilidade(self, area_id: str, data_str: str) -> bool:
        """Retorna apenas True (livre) ou False (ocupada), sem vazar código nem apartamento."""
        data_iso = validar_data_iso(data_str)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND ativa = 1 LIMIT 1;",
                (area_id, data_iso),
            ).fetchone()
            return row is None

    def listar_reservas_apartamento(self, apartamento: str) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT codigo, area, data
                FROM reservas
                WHERE apartamento = ? AND ativa = 1
                ORDER BY data, area, codigo;
                """,
                (apartamento,),
            ).fetchall()
            return [
                {"codigo": r["codigo"], "area": r["area"], "data": r["data"]}
                for r in rows
            ]

    def _gerar_codigo_unico(self, conn: sqlite3.Connection) -> str:
        """Gera código inédito que nunca colide com reservas ativas ou canceladas."""
        while True:
            codigo = f"RSV-{uuid.uuid4().hex[:8].upper()}"
            exists = conn.execute(
                "SELECT 1 FROM reservas WHERE codigo = ? LIMIT 1;",
                (codigo,),
            ).fetchone()
            if exists is None:
                return codigo

    def criar_reserva(
        self,
        apartamento: str,
        area_id: str,
        data_str: str,
        confirmation_id: str | None = None,
    ) -> dict[str, str]:
        """Grava reserva com exclusividade garantida no instante do INSERT (Garantia 5)."""
        data_iso = validar_data_iso(data_str)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")

            if confirmation_id:
                existente = conn.execute(
                    "SELECT codigo, area, data FROM reservas WHERE confirmation_id = ? LIMIT 1;",
                    (confirmation_id,),
                ).fetchone()
                if existente is not None:
                    conn.execute("COMMIT;")
                    return {
                        "codigo": existente["codigo"],
                        "area": existente["area"],
                        "data": existente["data"],
                    }

            codigo = self._gerar_codigo_unico(conn)
            try:
                conn.execute(
                    """
                    INSERT INTO reservas (codigo, apartamento, area, data, ativa, confirmation_id)
                    VALUES (?, ?, ?, ?, 1, ?);
                    """,
                    (codigo, apartamento, area_id, data_iso, confirmation_id),
                )
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK;")
                msg = str(exc)
                if "reservas.area, reservas.data" in msg or "uq_reserva_ativa_area_data" in msg:
                    raise AreaIndisponivelError(
                        "A área solicitada já está reservada para esta data."
                    ) from exc
                raise DadosInvalidosError(f"Não foi possível gravar a reserva: {msg}") from exc

            conn.execute("COMMIT;")
            return {"codigo": codigo, "area": area_id, "data": data_iso}
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def cancelar_reserva(
        self,
        apartamento: str,
        codigo: str | None = None,
        area_id: str | None = None,
        data_str: str | None = None,
    ) -> dict[str, str] | None:
        """Cancela exclusivamente uma reserva ativa pertencente ao apartamento da sessão."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")

            filtros = ["apartamento = ?", "ativa = 1"]
            params: list[Any] = [apartamento]

            if codigo and codigo.strip():
                filtros.append("UPPER(codigo) = UPPER(?)")
                params.append(codigo.strip())
            if area_id and area_id.strip():
                filtros.append("area = ?")
                params.append(area_id.strip())
            if data_str and data_str.strip():
                filtros.append("data = ?")
                params.append(validar_data_iso(data_str))

            if len(params) == 1:
                conn.execute("ROLLBACK;")
                return None

            where_clause = " AND ".join(filtros)
            rows = conn.execute(
                f"SELECT codigo, area, data FROM reservas WHERE {where_clause};",
                params,
            ).fetchall()

            if len(rows) != 1:
                conn.execute("ROLLBACK;")
                return None

            alvo = rows[0]
            conn.execute(
                "UPDATE reservas SET ativa = 0 WHERE codigo = ? AND apartamento = ? AND ativa = 1;",
                (alvo["codigo"], apartamento),
            )
            conn.execute("COMMIT;")
            return {
                "codigo": alvo["codigo"],
                "area": alvo["area"],
                "data": alvo["data"],
            }
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def listar_visitantes_apartamento(self, apartamento: str) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT nome, data
                FROM visitantes
                WHERE apartamento = ?
                ORDER BY data, nome, id;
                """,
                (apartamento,),
            ).fetchall()
            return [{"nome": r["nome"], "data": r["data"]} for r in rows]

    def autorizar_visitante(
        self,
        apartamento: str,
        nome: str,
        data_str: str,
        confirmation_id: str | None = None,
    ) -> dict[str, str]:
        nome_limpo = " ".join(nome.split()).strip()
        if not nome_limpo:
            raise DadosInvalidosError("O nome do visitante não pode estar vazio.")
        data_iso = validar_data_iso(data_str)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")

            if confirmation_id:
                existente = conn.execute(
                    "SELECT nome, data FROM visitantes WHERE confirmation_id = ? LIMIT 1;",
                    (confirmation_id,),
                ).fetchone()
                if existente is not None:
                    conn.execute("COMMIT;")
                    return {"nome": existente["nome"], "data": existente["data"]}

            conn.execute(
                """
                INSERT INTO visitantes (apartamento, nome, data, confirmation_id)
                VALUES (?, ?, ?, ?);
                """,
                (apartamento, nome_limpo, data_iso, confirmation_id),
            )
            conn.execute("COMMIT;")
            return {"nome": nome_limpo, "data": data_iso}
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
