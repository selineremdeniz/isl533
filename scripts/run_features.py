"""Uçuş bazında özellik dosyasından (ör. istanbul_flights_features_oct2026.parquet) yakıt tahmini.

Bu parquet nokta bazında yörünge DEĞİL, her satırı bir iniş uçuşu olan özet tablodur
(duration_min, distance_flown_km, direct_dist_km, holding_detected, rüzgar, trafik...).
Bu yüzden run_pipeline.py (nokta bazında yörünge bekler) yerine bu betik kullanılır.

Adımlar:
  1. icao24 → typecode (OpenSky aircraft DB) → OpenAP tipi
  2. Uçuş başına yaklaşık yakıt (OpenAP FuelFlow), iki parçalı iniş profiliyle:
       - süzülüş/iniş parçası: direct_dist_km kadar yol, ALT_TOP_FT'den yere alçalma
       - fazladan yol (vektörleme/holding): kalan süre, HOLD_ALT_FT'de yatay uçuş
     Yer hızı TAS yerine kullanılır, kütle = MTOW × MASS_FRAC (yaklaşım).
  3. Çıktı: girdi sütunları + typecode, openap_type, uçak özellikleri, fuel_kg,
     fuel_per_min, fuel_per_km.

Örnek:
    python scripts/run_features.py --features istanbul_flights_features_oct2026.parquet \
        --aircraft-db data/raw/aircraft_db.csv
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from yakit import aircraft  # noqa: E402
from yakit.fuel import _ff  # noqa: E402

warnings.filterwarnings("ignore")  # OpenAP'in tekrar eden uyarıları
np.seterr(all="ignore")

MS2KT = 1.94384
ALT_TOP_FT = 25_000   # bölgeye giriş irtifası varsayımı (kutu tavanı ~10 km)
HOLD_ALT_FT = 8_000   # vektörleme/holding irtifası varsayımı
MASS_FRAC = 0.70      # iniş kütlesi ≈ MTOW'un %70'i


def estimate_fuel(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    dur_s = df["duration_min"] * 60
    v = df["avg_velocity_mps"].fillna(df["distance_flown_km"] * 1000 / dur_s)
    t_desc = (df["direct_dist_km"] * 1000 / v).clip(upper=dur_s)
    t_extra = (dur_s - t_desc).clip(lower=0)
    vs_fpm = -(ALT_TOP_FT / (t_desc / 60)).clip(upper=3000)
    df["t_descent_min"] = t_desc / 60
    df["t_extra_min"] = t_extra / 60
    df["fuel_kg"] = np.nan
    df["mass_kg"] = np.nan
    for typ, idx in df.groupby("openap_type").groups.items():
        ff = _ff(typ)
        mass = aircraft.aircraft_props(typ)["mtow"] * MASS_FRAC
        tas = (v.loc[idx] * MS2KT).to_numpy()
        f_desc = ff.enroute(mass=mass, tas=tas, alt=ALT_TOP_FT / 2, vs=vs_fpm.loc[idx].to_numpy())
        f_lvl = ff.enroute(mass=mass, tas=tas, alt=HOLD_ALT_FT, vs=0)
        df.loc[idx, "fuel_kg"] = f_desc * t_desc.loc[idx].to_numpy() + f_lvl * t_extra.loc[idx].to_numpy()
        df.loc[idx, "mass_kg"] = mass
    df["fuel_per_min"] = df["fuel_kg"] / df["duration_min"]
    df["fuel_per_km"] = df["fuel_kg"] / df["distance_flown_km"].where(df["distance_flown_km"] > 1)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True, help="uçuş bazında özellik parquet'i")
    ap.add_argument("--aircraft-db", default=None, help="OpenSky aircraftDatabase.csv")
    ap.add_argument("--default-type", default=None, help="tipi bulunamayan uçuşlar için, örn. A320 (deneme)")
    ap.add_argument("--out", default="data/processed/flights_fuel.parquet")
    a = ap.parse_args()

    df = pd.read_parquet(a.features)
    df["icao24"] = df["icao24"].astype("string").str.strip().str.lower()
    if a.aircraft_db:
        db = aircraft.load_aircraft_db(a.aircraft_db)
        df = df.merge(db[["icao24", "typecode"]], on="icao24", how="left")
    else:
        df["typecode"] = pd.NA
    if a.default_type:
        df["typecode"] = df["typecode"].fillna(a.default_type.upper())
    df["openap_type"] = df["typecode"].map(aircraft.to_openap_type)

    props = {t: aircraft.aircraft_props(t) for t in df["openap_type"].dropna().unique()}
    for k in ["mtow", "engine", "n_engines", "wing_area"]:
        df[f"ac_{k}"] = df["openap_type"].map(lambda t: props.get(t, {}).get(k) if isinstance(t, str) else None)

    df = estimate_fuel(df)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(a.out, index=False)

    n = len(df)
    print(f"{n} uçuş → {a.out}")
    print(f"tipi bulunan: {df['typecode'].notna().sum()} ({df['typecode'].notna().mean():.1%}), "
          f"OpenAP ile yakıt hesaplanan: {df['fuel_kg'].notna().sum()} ({df['fuel_kg'].notna().mean():.1%})")
    print("\nEn sık OpenAP tipleri:\n", df["openap_type"].value_counts().head(10).to_string())
    print("\nYakıt (kg) özet:\n", df["fuel_kg"].describe().round(1).to_string())
    print("\nHavalimanı × holding ortalama yakıt (kg):\n",
          df.groupby(["airport", "holding_detected"])["fuel_kg"].agg(["count", "mean"]).round(1).to_string())


if __name__ == "__main__":
    main()
