"""Adaptador para arquivos públicos da CVM (Cadastro RCVM 175 e Informe Mensal FII).

Regras aprendidas na qualificação F0:
- Suporta tanto colunas RCVM 175 (``CNPJ_Fundo_Classe``, ``Nome_Fundo_Classe``)
  quanto colunas legadas (``CNPJ_Fundo``, ``Nome_Fundo``).
- Deduplica pela maior ``Versao`` para a mesma ``(cnpj, Data_Referencia)``.
- Aceita números negativos em CSV americano (``-0.008199``) sem confundir
  decimais de 3 casas (``106.198``) com separador de milhar.
- Valores vazios, ``-``, ``N/A`` viram ``None`` (nunca ``0``).
- Nunca infere ``categoria`` (``tijolo``/``papel``) a partir de ``Segmento_Atuacao``.
- Nunca resolve ``ticker -> cnpj`` por prefixo de ISIN quando há colisão entre CNPJs
  (ex.: ``BRTRXFCTF003``).
"""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping

from src.fii.http_client import HttpClientError, SafeHttpClient
from src.fii.models import FieldObservation

SOURCE_INF_MENSAL = "cvm_inf_mensal"
SOURCE_CADASTRO = "cvm_cadastro"

_EMPTY_TOKENS = frozenset({"", "-", "n/a", "na", "null", "none", "nd", "n/d"})
_REQUIRED_GERAL_CNPJ_COLS = ("CNPJ_Fundo_Classe", "CNPJ_Fundo")
_REQUIRED_COMP_COLS = ("Data_Referencia",)


@dataclass(frozen=True)
class CvmCadastroRecord:
    cnpj: str
    nome: str | None = None
    codigo_cvm: str | None = None
    isin: str | None = None
    administrador: str | None = None
    segmento: str | None = None
    situacao: str | None = None
    classe_anbima: str | None = None
    site: str | None = None


@dataclass(frozen=True)
class CvmMonthlyBundle:
    cadastro_by_cnpj: dict[str, CvmCadastroRecord] = field(default_factory=dict)
    indicadores_by_cnpj: dict[str, dict[str, dict[str, FieldObservation]]] = field(
        default_factory=dict
    )
    isin_prefix_to_cnpjs: dict[str, set[str]] = field(default_factory=dict)
    avisos: tuple[str, ...] = ()
    erros: tuple[str, ...] = ()


def _digits_only(value: str | None) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _first_present(row: Mapping[str, str | None], *keys: str) -> str | None:
    for key in keys:
        if key in row:
            val = row.get(key)
            if val is not None:
                text = str(val).strip()
                if text:
                    return text
    return None


def _parse_version(value: str | None) -> int:
    try:
        return int(str(value or "").strip())
    except ValueError:
        return 0


def _parse_competencia(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) >= 7 and text[4] == "-" and text[:4].isdigit() and text[5:7].isdigit():
        return text[:7]
    if len(text) == 10 and text[2] == "/" and text[5] == "/":
        return f"{text[6:10]}-{text[3:5]}"
    return None


def _parse_cvm_number(value: str | None) -> tuple[float | None, str | None]:
    """Interpreta número de CSV da CVM (ponto decimal, sinal negativo opcional)."""
    if value is None:
        return None, None
    raw = str(value).strip()
    if raw.lower() in _EMPTY_TOKENS:
        return None, None
    cleaned = raw.replace("\u00a0", "").replace(" ", "")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        num = float(cleaned)
    except ValueError:
        return None, raw
    if not math.isfinite(num):
        return None, raw
    return num, raw


def _make_obs(
    *,
    valor: float | int | None,
    valor_reportado: str | None,
    unidade: str | None,
    competencia: str,
    coletado_em: str,
    metodologia: str | None = None,
    estado_validacao: str | None = None,
) -> FieldObservation:
    if valor is None:
        state = estado_validacao or "ausente"
        conf: float | None = None
    else:
        state = estado_validacao or "extraido_auto"
        conf = 1.0 if state == "extraido_auto" else 0.7
    return {
        "valor": valor,
        "valor_reportado": valor_reportado,
        "unidade": unidade,
        "competencia": competencia,
        "fonte": SOURCE_INF_MENSAL,
        "coletado_em": coletado_em,
        "metodologia": metodologia,
        "pagina": None,
        "trecho_evidencia": None,
        "metodo_extracao": "cvm_csv",
        "confianca": conf,
        "estado_validacao": state,  # type: ignore[typeddict-item]
        "inputs_derivacao": None,
    }


def _iter_csv_files(payload: bytes, *, encoding: str = "latin-1") -> list[tuple[str, list[str], list[dict[str, str]]]]:
    """Extrai ``(nome, colunas, linhas)`` de um ZIP ou CSV único."""
    results: list[tuple[str, list[str], list[dict[str, str]]]] = []
    if payload[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            for name in zf.namelist():
                if not name.lower().endswith(".csv"):
                    continue
                with zf.open(name) as fp:
                    raw = fp.read()
                results.append(_decode_csv(name, raw, encoding=encoding))
    else:
        results.append(_decode_csv("data.csv", payload, encoding=encoding))
    return results


def _decode_csv(name: str, raw: bytes, *, encoding: str = "latin-1") -> tuple[str, list[str], list[dict[str, str]]]:
    text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode(encoding, errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    cols = [c.strip() for c in (reader.fieldnames or []) if c]
    rows: list[dict[str, str]] = []
    for row in reader:
        if not row:
            continue
        rows.append(row)
    return name, cols, rows


def _has_any_col(cols: list[str], candidates: tuple[str, ...]) -> bool:
    col_set = set(cols)
    return any(c in col_set for c in candidates)


def _select_latest_versions(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Mantém apenas a maior ``Versao`` para cada ``(cnpj, competencia)``."""
    best: dict[tuple[str, str], tuple[int, dict[str, str]]] = {}
    for row in rows:
        cnpj = _digits_only(_first_present(row, *_REQUIRED_GERAL_CNPJ_COLS))
        comp = _parse_competencia(_first_present(row, "Data_Referencia"))
        if len(cnpj) != 14 or not comp:
            continue
        ver = _parse_version(_first_present(row, "Versao"))
        key = (cnpj, comp)
        prev = best.get(key)
        if prev is None or ver >= prev[0]:
            best[key] = (ver, row)
    return [item[1] for item in best.values()]


def _month_cutoff(history_months: int, *, now: datetime | None = None) -> str:
    ref = now or datetime.now(timezone.utc)
    total = ref.year * 12 + (ref.month - 1) - max(0, history_months - 1)
    year, month_idx = divmod(total, 12)
    return f"{year:04d}-{month_idx + 1:02d}"


def parse_cadastro_payload(payload: bytes) -> tuple[dict[str, CvmCadastroRecord], tuple[str, ...]]:
    """Parseia ``registro_fundo_classe.zip`` ou ``cad_fi.csv`` da CVM."""
    try:
        files = _iter_csv_files(payload)
    except (zipfile.BadZipFile, UnicodeDecodeError, csv.Error) as exc:
        return {}, (f"cvm_cadastro_invalido: {type(exc).__name__}",)

    records: dict[str, CvmCadastroRecord] = {}
    for name, cols, rows in files:
        lower_name = name.lower()
        if "subclasse" in lower_name:
            continue
        if not _has_any_col(cols, ("CNPJ_Fundo", "CNPJ_Classe", "CNPJ_FUNDO", "CNPJ_Fundo_Classe")):
            continue
        for row in rows:
            tipo = (_first_present(row, "Tipo_Fundo", "Tipo_Classe", "TP_FUNDO") or "").upper()
            if tipo and "FII" not in tipo:
                continue
            cnpj = _digits_only(
                _first_present(row, "CNPJ_Fundo", "CNPJ_Classe", "CNPJ_FUNDO", "CNPJ_Fundo_Classe")
            )
            if len(cnpj) != 14:
                continue
            records[cnpj] = CvmCadastroRecord(
                cnpj=cnpj,
                nome=_first_present(row, "Denominacao_Social", "DENOM_SOCIAL", "Nome_Fundo_Classe", "Nome_Fundo"),
                codigo_cvm=_first_present(row, "Codigo_CVM", "CD_CVM"),
                situacao=_first_present(row, "Situacao", "SIT"),
                classe_anbima=_first_present(row, "Classificacao_Anbima", "CLASSE_ANBIMA"),
                administrador=_first_present(row, "Administrador", "ADMIN"),
            )
    if not records and not files:
        return {}, ("cvm_schema_inesperado",)
    return records, ()


def parse_inf_mensal_payload(
    payload: bytes,
    *,
    history_months: int = 12,
    coletado_em: str | None = None,
    now: datetime | None = None,
) -> CvmMonthlyBundle:
    """Parseia ``inf_mensal_fii_YYYY.zip`` (geral, ativo_passivo e complemento)."""
    collected = coletado_em or datetime.now(timezone.utc).isoformat()
    cutoff = _month_cutoff(history_months, now=now)
    avisos: list[str] = []

    try:
        files = _iter_csv_files(payload)
    except (zipfile.BadZipFile, UnicodeDecodeError, csv.Error) as exc:
        return CvmMonthlyBundle(erros=(f"cvm_inf_mensal_invalido: {type(exc).__name__}",))

    if not files:
        return CvmMonthlyBundle(erros=("cvm_schema_inesperado",))

    cadastro_by_cnpj: dict[str, CvmCadastroRecord] = {}
    indicadores: dict[str, dict[str, dict[str, FieldObservation]]] = {}
    isin_prefix_to_cnpjs: dict[str, set[str]] = {}
    recognized_any = False

    def ensure_comp(cnpj: str, comp: str) -> dict[str, FieldObservation]:
        return indicadores.setdefault(cnpj, {}).setdefault(comp, {})

    for name, cols, raw_rows in files:
        lower_name = name.lower()
        if not _has_any_col(cols, _REQUIRED_GERAL_CNPJ_COLS) or not _has_any_col(
            cols, _REQUIRED_COMP_COLS
        ):
            continue
        rows = _select_latest_versions(raw_rows)

        if "geral" in lower_name:
            recognized_any = True
            for row in rows:
                cnpj = _digits_only(_first_present(row, *_REQUIRED_GERAL_CNPJ_COLS))
                comp = _parse_competencia(_first_present(row, "Data_Referencia"))
                if len(cnpj) != 14 or not comp:
                    continue
                isin = _first_present(row, "Codigo_ISIN")
                if isin:
                    isin_upper = isin.upper()
                    if isin_upper.startswith("BR") and len(isin_upper) >= 6:
                        isin_prefix_to_cnpjs.setdefault(isin_upper[2:6], set()).add(cnpj)
                cadastro_by_cnpj[cnpj] = CvmCadastroRecord(
                    cnpj=cnpj,
                    nome=_first_present(row, "Nome_Fundo_Classe", "Nome_Fundo"),
                    isin=isin,
                    administrador=_first_present(row, "Nome_Administrador"),
                    segmento=_first_present(row, "Segmento_Atuacao"),
                    site=_first_present(row, "Site"),
                )
                if comp >= cutoff:
                    qtd_raw = _first_present(row, "Quantidade_Cotas_Emitidas")
                    if qtd_raw is not None:
                        qtd, rep = _parse_cvm_number(qtd_raw)
                        if qtd is not None:
                            ensure_comp(cnpj, comp)["qtd_cotas"] = _make_obs(
                                valor=qtd,
                                valor_reportado=rep,
                                unidade="unidades",
                                competencia=comp,
                                coletado_em=collected,
                            )

        elif "ativo_passivo" in lower_name:
            recognized_any = True
            mapping = (
                ("Total_Passivo", "passivo_total", "BRL"),
                ("Obrigacoes_Securitizacao_Recebiveis", "obrigacoes_cri", "BRL"),
                ("Disponibilidades", "caixa_tvm", "BRL"),
            )
            for row in rows:
                cnpj = _digits_only(_first_present(row, *_REQUIRED_GERAL_CNPJ_COLS))
                comp = _parse_competencia(_first_present(row, "Data_Referencia"))
                if len(cnpj) != 14 or not comp or comp < cutoff:
                    continue
                bucket = ensure_comp(cnpj, comp)
                # Soma de componentes de liquidez quando presentes (caixa_tvm).
                liq_parts = (
                    "Disponibilidades",
                    "Titulos_Publicos",
                    "Titulos_Privados",
                    "Fundos_Renda_Fixa",
                )
                if any(col in row for col in liq_parts):
                    total_liq = 0.0
                    has_liq = False
                    for col in liq_parts:
                        val, _ = _parse_cvm_number(row.get(col))
                        if val is not None:
                            total_liq += val
                            has_liq = True
                    if has_liq:
                        bucket["caixa_tvm"] = _make_obs(
                            valor=round(total_liq, 2),
                            valor_reportado=None,
                            unidade="BRL",
                            competencia=comp,
                            coletado_em=collected,
                            metodologia="soma_disponibilidades_titulos_fundos_rf_cvm",
                        )

                for col, canonical, unit in mapping:
                    if canonical == "caixa_tvm" and "caixa_tvm" in bucket:
                        continue
                    if col not in row:
                        continue
                    num, rep = _parse_cvm_number(row.get(col))
                    if num is None and rep is None:
                        continue
                    bucket[canonical] = _make_obs(
                        valor=num,
                        valor_reportado=rep,
                        unidade=unit,
                        competencia=comp,
                        coletado_em=collected,
                        estado_validacao="revisao_necessaria" if num is None and rep is not None else None,
                    )

        elif "complemento" in lower_name:
            recognized_any = True
            mapping = (
                ("Patrimonio_Liquido", "patrimonio_liquido", "BRL"),
                ("Valor_Ativo", "ativo_total", "BRL"),
                ("Valor_Patrimonial_Cotas", "valor_patrimonial_cota", "BRL/cota"),
                ("Cotas_Emitidas", "qtd_cotas", "unidades"),
            )
            for row in rows:
                cnpj = _digits_only(_first_present(row, *_REQUIRED_GERAL_CNPJ_COLS))
                comp = _parse_competencia(_first_present(row, "Data_Referencia"))
                if len(cnpj) != 14 or not comp or comp < cutoff:
                    continue
                bucket = ensure_comp(cnpj, comp)
                for col, canonical, unit in mapping:
                    if col not in row:
                        continue
                    num, rep = _parse_cvm_number(row.get(col))
                    if num is None and rep is None:
                        continue
                    bucket[canonical] = _make_obs(
                        valor=num,
                        valor_reportado=rep,
                        unidade=unit,
                        competencia=comp,
                        coletado_em=collected,
                        estado_validacao="revisao_necessaria" if num is None and rep is not None else None,
                    )
                if "Percentual_Dividend_Yield_Mes" in row:
                    dy_num, dy_rep = _parse_cvm_number(row.get("Percentual_Dividend_Yield_Mes"))
                    if dy_num is not None and dy_num < 0:
                        avisos.append(f"cvm_dy_mes_negativo:{cnpj}:{comp}")

    if not recognized_any:
        return CvmMonthlyBundle(erros=("cvm_schema_inesperado",))

    return CvmMonthlyBundle(
        cadastro_by_cnpj=cadastro_by_cnpj,
        indicadores_by_cnpj=indicadores,
        isin_prefix_to_cnpjs=isin_prefix_to_cnpjs,
        avisos=tuple(dict.fromkeys(avisos)),
    )


def resolve_cnpj_for_ticker(
    ticker: str,
    *,
    configured_cnpj: str | None,
    bundle: CvmMonthlyBundle,
) -> tuple[str | None, str | None]:
    """Resolve CNPJ priorizando mapeamento explícito; evita colisão de ISIN."""
    if configured_cnpj:
        return _digits_only(configured_cnpj), None
    prefix = ticker[:4].upper()
    candidates = sorted(bundle.isin_prefix_to_cnpjs.get(prefix, set()))
    if len(candidates) == 1:
        return candidates[0], None
    if len(candidates) > 1:
        return None, f"isin_ambiguo:{ticker}:{len(candidates)}"
    return None, None


def load_cvm_bundle(
    *,
    cadastro_url: str,
    inf_mensal_url: str,
    client: SafeHttpClient,
    history_months: int = 12,
    coletado_em: str | None = None,
) -> CvmMonthlyBundle:
    """Baixa (uma única vez por execução) e parseia os arquivos configurados da CVM."""
    if not cadastro_url and not inf_mensal_url:
        return CvmMonthlyBundle(avisos=("fonte_nao_configurada",))

    avisos: list[str] = []
    erros: list[str] = []
    cadastro: dict[str, CvmCadastroRecord] = {}
    indicadores: dict[str, dict[str, dict[str, FieldObservation]]] = {}
    isin_map: dict[str, set[str]] = {}

    if cadastro_url:
        try:
            raw_cad, _ = client.get_bytes(cadastro_url)
            cad_records, cad_erros = parse_cadastro_payload(raw_cad)
            cadastro.update(cad_records)
            erros.extend(cad_erros)
        except HttpClientError as exc:
            erros.append(f"cvm_cadastro_{exc.code}")

    if inf_mensal_url:
        try:
            raw_inf, _ = client.get_bytes(inf_mensal_url)
            monthly = parse_inf_mensal_payload(
                raw_inf,
                history_months=history_months,
                coletado_em=coletado_em,
            )
            # Dados de inf_mensal_geral complementam cadastro sem perder campos de registro_fundo_classe.
            for cnpj, rec in monthly.cadastro_by_cnpj.items():
                prev = cadastro.get(cnpj)
                if prev is None:
                    cadastro[cnpj] = rec
                else:
                    cadastro[cnpj] = CvmCadastroRecord(
                        cnpj=cnpj,
                        nome=prev.nome or rec.nome,
                        codigo_cvm=prev.codigo_cvm or rec.codigo_cvm,
                        isin=rec.isin or prev.isin,
                        administrador=rec.administrador or prev.administrador,
                        segmento=rec.segmento or prev.segmento,
                        situacao=prev.situacao or rec.situacao,
                        classe_anbima=prev.classe_anbima or rec.classe_anbima,
                        site=rec.site or prev.site,
                    )
            indicadores = monthly.indicadores_by_cnpj
            isin_map = monthly.isin_prefix_to_cnpjs
            avisos.extend(monthly.avisos)
            erros.extend(monthly.erros)
        except HttpClientError as exc:
            erros.append(f"cvm_inf_mensal_{exc.code}")

    return CvmMonthlyBundle(
        cadastro_by_cnpj=cadastro,
        indicadores_by_cnpj=indicadores,
        isin_prefix_to_cnpjs=isin_map,
        avisos=tuple(dict.fromkeys(avisos)),
        erros=tuple(dict.fromkeys(erros)),
    )
