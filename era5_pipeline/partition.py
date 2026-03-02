"""Hourly rain/snow partition using TopoSCALE-interpolated temperature.

Methodology: for each pixel x hour, if T(z_pixel) < threshold -> snow, else rain.
Then aggregate to daily totals. Multi-threshold in one pass.

Usage:
    era5-partition --temperature-csv temp.csv --era5land-csv precip.csv --out-csv out.csv
    python -m era5_pipeline.partition ...
    from era5_pipeline.partition import partition_rain_snow
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from era5_pipeline.config import DEFAULT_THRESHOLDS_C


def partition_rain_snow(
    temperature_df: pd.DataFrame,
    precip_df: pd.DataFrame,
    thresholds: list[float] | None = None,
) -> pd.DataFrame:
    """Partition hourly precipitation into rain/snow using multi-threshold approach.

    Parameters
    ----------
    temperature_df : DataFrame
        Columns: pixel_id, date, hour, T_pixel_C (from toposcale.py)
    precip_df : DataFrame
        Columns: pixel_id, date, hour, total_precip_m
        Hourly total precipitation in meters water equivalent.
    thresholds : list[float], optional
        Temperature thresholds in Celsius. Default: [-1, 0, 1, 1.5, 2]

    Returns
    -------
    DataFrame
        Columns: pixel_id, date, threshold_C, snow_corrected_m, rain_corrected_m
        Daily aggregated values for each threshold.
    """
    if thresholds is None:
        thresholds = DEFAULT_THRESHOLDS_C

    # Merge temperature and precipitation on pixel_id + date + hour
    merge_keys = ["pixel_id", "date", "hour"]
    hourly = pd.merge(temperature_df, precip_df, on=merge_keys, how="inner")

    if hourly.empty:
        print("[partition] WARNING: no matching records after merge — check data alignment")
        return pd.DataFrame(columns=["pixel_id", "date", "threshold_C", "snow_corrected_m", "rain_corrected_m"])

    results = []
    for thresh in thresholds:
        is_snow = hourly["T_pixel_C"] < thresh
        df_thresh = hourly.copy()
        df_thresh["snow_m"] = df_thresh["total_precip_m"].where(is_snow, 0.0)
        df_thresh["rain_m"] = df_thresh["total_precip_m"].where(~is_snow, 0.0)

        # Aggregate to daily
        daily = (
            df_thresh.groupby(["pixel_id", "date"], as_index=False)
            .agg(snow_corrected_m=("snow_m", "sum"), rain_corrected_m=("rain_m", "sum"))
        )
        daily["threshold_C"] = thresh
        results.append(daily)

    out = pd.concat(results, ignore_index=True)
    out = out.sort_values(["pixel_id", "date", "threshold_C"]).reset_index(drop=True)

    n_pixels = out["pixel_id"].nunique()
    n_days = out["date"].nunique()
    print(f"[partition] {len(out)} rows ({n_pixels} pixels x {n_days} days x {len(thresholds)} thresholds)")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Partition hourly precipitation into rain/snow using TopoSCALE temperature",
    )
    parser.add_argument(
        "--temperature-csv",
        type=Path,
        required=True,
        help="CSV from era5-interpolate (pixel_id, date, hour, T_pixel_C)",
    )
    parser.add_argument(
        "--era5land-csv",
        type=Path,
        required=True,
        help="CSV with hourly ERA5-Land precipitation (pixel_id, date, hour, total_precip_m)",
    )
    parser.add_argument(
        "--thresholds",
        type=str,
        default=",".join(str(t) for t in DEFAULT_THRESHOLDS_C),
        help="Comma-separated temperature thresholds in Celsius (default: -1,0,1,1.5,2)",
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        required=True,
        help="Output CSV path",
    )
    args = parser.parse_args()

    thresholds = [float(t.strip()) for t in args.thresholds.split(",")]

    temp_df = pd.read_csv(args.temperature_csv)
    precip_df = pd.read_csv(args.era5land_csv)

    out = partition_rain_snow(temp_df, precip_df, thresholds)

    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.out_csv, index=False)
    print(f"[partition] Wrote {args.out_csv} ({len(out)} rows)")


if __name__ == "__main__":
    main()
