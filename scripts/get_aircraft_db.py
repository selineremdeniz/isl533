"""icao24 → typecode veritabanını indirip data/raw/aircraft_db.csv olarak yazar.

Kaynak: wiedehopf/tar1090-db (GitHub, ADS-B topluluğunun güncel tuttuğu veritabanı).
OpenSky'nin aircraftDatabase.csv'si de kullanılabilir; aircraft.load_aircraft_db ikisini de okur.

    python scripts/get_aircraft_db.py
"""
from pathlib import Path

import pandas as pd

URL = "https://raw.githubusercontent.com/wiedehopf/tar1090-db/csv/aircraft.csv.gz"
OUT = Path("data/raw/aircraft_db.csv")

if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    db = pd.read_csv(URL, sep=";", header=None, dtype=str, usecols=[0, 1, 2, 4],
                     names=["icao24", "registration", "typecode", "model"])
    db.to_csv(OUT, index=False)
    print(f"{len(db)} uçak → {OUT}")
