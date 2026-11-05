"""Cached loaders for the synthetic dataset (read-only reference data).

The registries back the mock GSTIN / Udyam lookup APIs; the catalogue powers
the advisor and quotes; leads power ML + partner analytics.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

from app.core.config import get_settings
from app.schemas.common import Product


def data_path(name: str) -> Path:
    return get_settings().data_dir / name


def _split(value: object, sep: str) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    text = str(value).strip()
    return [p.strip() for p in text.split(sep) if p.strip()] if text else []


@lru_cache
def catalogue_df() -> pd.DataFrame:
    return pd.read_csv(data_path("product_catalogue.csv"), dtype={"product_id": str})


@lru_cache
def products() -> dict[str, Product]:
    """product_id -> Product, in catalogue order."""
    out: dict[str, Product] = {}
    for row in catalogue_df().to_dict(orient="records"):
        out[row["product_id"]] = Product(
            product_id=row["product_id"],
            category=row["category"],
            product_name=row["product_name"],
            description=row["description"],
            unit=row["unit"],
            price_min_inr=int(row["price_min_inr_per_month"]),
            price_max_inr=int(row["price_max_inr_per_month"]),
            setup_fee_inr=int(row["one_time_setup_inr"]),
            min_contract_months=int(row["min_contract_months"]),
            city_tiers=[int(t) for t in _split(row["available_city_tiers"], ";")],
            min_employees=int(row["min_employees"]),
            min_sites=int(row["min_sites"]),
            requires_gstin=str(row["requires_gstin"]).strip().upper() == "Y",
            requires_one_of=_split(row["requires_one_of"], "|"),
            install_days=int(row["typical_install_days"]),
            target_segments=_split(row["target_segments"], ";"),
        )
    return out


def get_product(product_id: str) -> Product | None:
    return products().get(product_id.strip().upper())


@lru_cache
def gstin_registry_df() -> pd.DataFrame:
    return pd.read_csv(data_path("mock_gstin_registry.csv"), dtype=str).fillna("")


@lru_cache
def gstin_registry() -> dict[str, dict[str, str]]:
    """GSTIN -> record dict (gstin, legal_name, trade_name, constitution,
    principal_place_of_business, state, registration_date, status)."""
    df = gstin_registry_df()
    return {r["gstin"].strip().upper(): r for r in df.to_dict(orient="records")}


@lru_cache
def udyam_registry_df() -> pd.DataFrame:
    return pd.read_csv(data_path("mock_udyam_registry.csv"), dtype=str).fillna("")


@lru_cache
def udyam_registry() -> dict[str, dict[str, str]]:
    """Udyam number -> record dict (udyam_number, enterprise_name,
    enterprise_type, major_activity, nic_description, state, city,
    date_of_registration)."""
    df = udyam_registry_df()
    return {r["udyam_number"].strip().upper(): r for r in df.to_dict(orient="records")}


@lru_cache
def leads_df() -> pd.DataFrame:
    df = pd.read_csv(data_path("smb_leads.csv"))
    return df


def kyc_documents_dir() -> Path:
    return data_path("kyc_documents")


def ground_truth_path(name: str) -> Path:
    return data_path("ground_truth") / name
