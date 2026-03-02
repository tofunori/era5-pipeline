"""TopoSCALE temperature interpolation (Fiddes & Gruber 2014).

Interpolates ERA5 pressure-level temperature to glacier pixel elevations
using the two bracketing pressure levels.

Usage:
    era5-interpolate --era5-nc /db/era5/file.nc --db modis.duckdb --region 02-03 --out-csv out.csv
    python -m era5_pipeline.toposcale ...
    from era5_pipeline.toposcale import interpolate_temperature
"""

from __future__ import annotations

import argparse
from pathlib import Path

from era5_pipeline._cli import add_db_arg, add_region_arg
from era5_pipeline.config import G, normalize_region, validate_region


def load_pixel_elevations(db_path: Path, region: str) -> pd.DataFrame:
    """Load pixel_id + elevation from the DuckDB modis.pixel_static table.

    Returns DataFrame with columns: pixel_id, elevation, latitude, longitude.
    """
    import duckdb  # lazy: only needed at runtime

    region_us = normalize_region(region)
    con = duckdb.connect(str(db_path), read_only=True)
    df = con.execute(
        """
        SELECT DISTINCT pixel_id, elevation, latitude, longitude
        FROM modis.pixel_static
        WHERE region = ? AND elevation IS NOT NULL
        """,
        [region_us],
    ).fetchdf()
    con.close()

    if df.empty:
        raise ValueError(f"No pixels with elevation found for region {region_us!r}")
    print(f"[toposcale] Loaded {len(df)} pixels from {db_path.name}")
    return df


def interpolate_temperature(
    era5_nc: Path,
    pixel_elevations: pd.DataFrame,
) -> pd.DataFrame:
    """Interpolate ERA5 pressure-level temperature to each pixel elevation.

    Algorithm (Fiddes & Gruber 2014):
      1. Open ERA5 NetCDF with T(time, level, lat, lon) and Z(time, level, lat, lon)
      2. Convert geopotential to altitude: z = geopotential / g
      3. For each pixel, find nearest ERA5 grid cell
      4. For each time step, find the two pressure levels bracketing the pixel altitude
      5. Linearly interpolate T between those two levels
      6. Handle below-surface case (pixel below lowest level) via clamping

    Returns DataFrame: pixel_id, date, hour, T_pixel_K, T_pixel_C, z_pixel_m, lapse_rate_Ckm
    """
    import numpy as np
    import pandas as pd
    import xarray as xr

    ds = xr.open_dataset(era5_nc)

    # Identify variable names (CDS naming can vary)
    t_var = "t" if "t" in ds else "temperature"
    z_var = "z" if "z" in ds else "geopotential"

    temp = ds[t_var]  # (time, level, lat, lon)
    geo = ds[z_var]   # (time, level, lat, lon)

    era5_lats = ds["latitude"].values
    era5_lons = ds["longitude"].values

    results = []

    for _, px in pixel_elevations.iterrows():
        z_pixel = px["elevation"]
        px_lat = px["latitude"]
        px_lon = px["longitude"]

        # Nearest ERA5 grid cell
        lat_idx = int(np.argmin(np.abs(era5_lats - px_lat)))
        lon_idx = int(np.argmin(np.abs(era5_lons - px_lon)))

        # Extract profiles at this grid cell: (time, level)
        t_profile = temp[:, :, lat_idx, lon_idx].values  # (time, level)
        z_profile = geo[:, :, lat_idx, lon_idx].values / G  # geopotential -> meters

        times = pd.to_datetime(ds["time"].values)

        for ti, dt in enumerate(times):
            z_col = z_profile[ti, :]  # altitude at each pressure level
            t_col = t_profile[ti, :]  # temperature at each pressure level

            # Sort by altitude ascending (low pressure = high altitude)
            sort_idx = np.argsort(z_col)
            z_sorted = z_col[sort_idx]
            t_sorted = t_col[sort_idx]

            # Find bracketing levels
            if z_pixel <= z_sorted[0]:
                # Below lowest level — clamp to surface
                t_interp = t_sorted[0]
                lapse = np.nan
            elif z_pixel >= z_sorted[-1]:
                # Above highest level — extrapolate from top two
                dz = z_sorted[-1] - z_sorted[-2]
                dt_lev = t_sorted[-1] - t_sorted[-2]
                lapse = (dt_lev / dz) * 1000 if dz > 0 else np.nan
                t_interp = t_sorted[-1] + (dt_lev / dz) * (z_pixel - z_sorted[-1]) if dz > 0 else t_sorted[-1]
            else:
                # Normal case: find two bracketing levels
                idx_above = int(np.searchsorted(z_sorted, z_pixel))
                idx_below = idx_above - 1

                z_lo = z_sorted[idx_below]
                z_hi = z_sorted[idx_above]
                t_lo = t_sorted[idx_below]
                t_hi = t_sorted[idx_above]

                dz = z_hi - z_lo
                frac = (z_pixel - z_lo) / dz if dz > 0 else 0.0
                t_interp = t_lo + frac * (t_hi - t_lo)
                lapse = ((t_hi - t_lo) / dz) * 1000 if dz > 0 else np.nan  # K/km

            results.append({
                "pixel_id": int(px["pixel_id"]),
                "date": dt.strftime("%Y-%m-%d"),
                "hour": dt.hour,
                "T_pixel_K": round(float(t_interp), 3),
                "T_pixel_C": round(float(t_interp) - 273.15, 3),
                "z_pixel_m": round(float(z_pixel), 1),
                "lapse_rate_Ckm": round(float(lapse), 3) if not np.isnan(lapse) else None,
            })

    ds.close()

    df = pd.DataFrame(results)
    print(f"[toposcale] Interpolated {len(df)} records ({df['pixel_id'].nunique()} pixels)")
    return df


def main() -> None:
    parser = argparse.ArgumentParser(
        description="TopoSCALE: interpolate ERA5 temperature to glacier pixel elevations",
    )
    parser.add_argument(
        "--era5-nc",
        type=Path,
        required=True,
        help="ERA5 pressure-level NetCDF file",
    )
    add_db_arg(parser)
    add_region_arg(parser)
    parser.add_argument(
        "--out-csv",
        type=Path,
        required=True,
        help="Output CSV path",
    )
    args = parser.parse_args()

    validate_region(args.region)
    pixels = load_pixel_elevations(args.db, args.region)
    df = interpolate_temperature(args.era5_nc, pixels)

    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out_csv, index=False)
    print(f"[toposcale] Wrote {args.out_csv} ({len(df)} rows)")


if __name__ == "__main__":
    main()
