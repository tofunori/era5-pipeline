"""Ingest ERA5 results into DuckDB (schema era5) and create cross-schema views.

Creates:
  - era5.temperature_at_pixel  (TopoSCALE daily T + lapse rate)
  - era5.precipitation_era5land (raw ERA5-Land precip + snowfall)
  - era5.snow_partition_corrected (re-partitioned snow by threshold)
  - modis.obs_with_era5  (JOIN albedo + T + precip + corrected snow)

Usage:
    era5-ingest --db modis.duckdb --temperature-csv temp.csv --partition-csv part.csv
    python -m era5_pipeline.ingest ...
    from era5_pipeline.ingest import ingest_era5
"""

from __future__ import annotations

import argparse
from pathlib import Path

from era5_pipeline._cli import add_db_arg


def _sql_str(value: str) -> str:
    return value.replace("'", "''")


def ingest_era5(
    db_path: Path,
    temperature_csv: Path | None = None,
    era5land_csv: Path | None = None,
    partition_csv: Path | None = None,
) -> None:
    """Ingest ERA5 CSV outputs into DuckDB.

    Each CSV argument is optional — only the provided ones are ingested.
    The cross-schema view modis.obs_with_era5 is always (re)created.
    """
    import duckdb

    con = duckdb.connect(str(db_path))
    con.execute("CREATE SCHEMA IF NOT EXISTS era5")

    if temperature_csv is not None:
        print(f"[ingest] Loading temperature: {temperature_csv}")
        csv_path = _sql_str(str(temperature_csv))
        con.execute("DROP TABLE IF EXISTS era5.temperature_at_pixel")
        con.execute(
            f"""
            CREATE TABLE era5.temperature_at_pixel AS
            SELECT
                pixel_id::BIGINT AS pixel_id,
                date::DATE AS date,
                hour::INTEGER AS hour,
                T_pixel_K::DOUBLE AS t_pixel_k,
                T_pixel_C::DOUBLE AS t_pixel_c,
                z_pixel_m::DOUBLE AS z_pixel_m,
                lapse_rate_Ckm::DOUBLE AS lapse_rate_c_per_km
            FROM read_csv_auto('{csv_path}')
            """
        )
        n = con.execute("SELECT count(*) FROM era5.temperature_at_pixel").fetchone()[0]
        print(f"[ingest] era5.temperature_at_pixel: {n} rows")

    if era5land_csv is not None:
        print(f"[ingest] Loading ERA5-Land precip: {era5land_csv}")
        csv_path = _sql_str(str(era5land_csv))
        con.execute("DROP TABLE IF EXISTS era5.precipitation_era5land")
        con.execute(
            f"""
            CREATE TABLE era5.precipitation_era5land AS
            SELECT
                pixel_id::BIGINT AS pixel_id,
                date::DATE AS date,
                total_precip_m::DOUBLE AS total_precip_m,
                snowfall_m::DOUBLE AS snowfall_m,
                temperature_2m_K::DOUBLE AS temperature_2m_k
            FROM read_csv_auto('{csv_path}')
            """
        )
        n = con.execute("SELECT count(*) FROM era5.precipitation_era5land").fetchone()[0]
        print(f"[ingest] era5.precipitation_era5land: {n} rows")

    if partition_csv is not None:
        print(f"[ingest] Loading partition: {partition_csv}")
        csv_path = _sql_str(str(partition_csv))
        con.execute("DROP TABLE IF EXISTS era5.snow_partition_corrected")
        con.execute(
            f"""
            CREATE TABLE era5.snow_partition_corrected AS
            SELECT
                pixel_id::BIGINT AS pixel_id,
                date::DATE AS date,
                threshold_C::DOUBLE AS threshold_c,
                snow_corrected_m::DOUBLE AS snow_corrected_m,
                rain_corrected_m::DOUBLE AS rain_corrected_m
            FROM read_csv_auto('{csv_path}')
            """
        )
        n = con.execute("SELECT count(*) FROM era5.snow_partition_corrected").fetchone()[0]
        print(f"[ingest] era5.snow_partition_corrected: {n} rows")

    # Cross-schema view: modis.obs + era5 temperature + partition (threshold=1.5 default)
    _create_obs_with_era5_view(con)

    con.close()
    print(f"[ingest] Done: {db_path}")


def _create_obs_with_era5_view(con: duckdb.DuckDBPyConnection) -> None:  # type: ignore[name-defined]
    """Create modis.obs_with_era5 view joining albedo + ERA5 data."""
    # Check which ERA5 tables exist
    tables = {
        row[0]
        for row in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'era5'"
        ).fetchall()
    }

    if not tables:
        print("[ingest] No ERA5 tables found — skipping obs_with_era5 view")
        return

    # Build the view with available tables
    # Use daily average T for the join (average across hours)
    joins = []
    extra_cols = []

    if "temperature_at_pixel" in tables:
        joins.append(
            """
            LEFT JOIN (
                SELECT pixel_id, date,
                       avg(t_pixel_c) AS t_pixel_c_daily,
                       avg(lapse_rate_c_per_km) AS lapse_rate_c_per_km,
                       any_value(z_pixel_m) AS z_pixel_m
                FROM era5.temperature_at_pixel
                GROUP BY pixel_id, date
            ) t ON o.pixel_id = t.pixel_id AND o.date = t.date
            """
        )
        extra_cols.extend(["t.t_pixel_c_daily", "t.lapse_rate_c_per_km", "t.z_pixel_m"])

    if "precipitation_era5land" in tables:
        joins.append(
            "LEFT JOIN era5.precipitation_era5land pl ON o.pixel_id = pl.pixel_id AND o.date = pl.date"
        )
        extra_cols.extend(["pl.total_precip_m", "pl.snowfall_m", "pl.temperature_2m_k"])

    if "snow_partition_corrected" in tables:
        # Default to threshold 1.5C for the view
        joins.append(
            """
            LEFT JOIN era5.snow_partition_corrected sp
              ON o.pixel_id = sp.pixel_id AND o.date = sp.date AND sp.threshold_c = 1.5
            """
        )
        extra_cols.extend(["sp.snow_corrected_m", "sp.rain_corrected_m"])

    if not extra_cols:
        return

    extra_select = ",\n          ".join(extra_cols)
    join_sql = "\n        ".join(joins)

    con.execute("CREATE SCHEMA IF NOT EXISTS modis")
    con.execute(
        f"""
        CREATE OR REPLACE VIEW modis.obs_with_era5 AS
        SELECT
          o.*,
          {extra_select}
        FROM modis.obs o
        {join_sql}
        """
    )
    print("[ingest] Created view modis.obs_with_era5")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest ERA5 results into DuckDB (schema era5)",
    )
    add_db_arg(parser)
    parser.add_argument(
        "--temperature-csv",
        type=Path,
        default=None,
        help="TopoSCALE output CSV (pixel_id, date, hour, T_pixel_C, ...)",
    )
    parser.add_argument(
        "--era5land-csv",
        type=Path,
        default=None,
        help="ERA5-Land precipitation CSV (pixel_id, date, total_precip_m, snowfall_m)",
    )
    parser.add_argument(
        "--partition-csv",
        type=Path,
        default=None,
        help="Rain/snow partition CSV (pixel_id, date, threshold_C, snow_corrected_m, ...)",
    )
    args = parser.parse_args()

    ingest_era5(
        db_path=args.db,
        temperature_csv=args.temperature_csv,
        era5land_csv=args.era5land_csv,
        partition_csv=args.partition_csv,
    )


if __name__ == "__main__":
    main()
