"""Download ERA5 pressure-level data (temperature + geopotential) via CDS API.

Usage:
    era5-download --region 02-03 --year 2023 --months 06,07,08 --out-dir /db/era5
    python -m era5_pipeline.download --region 02-03 --year 2023 --months 06,07,08
    from era5_pipeline.download import download_pressure_levels
"""

from __future__ import annotations

import argparse
from pathlib import Path

from era5_pipeline._cli import add_region_arg, parse_months
from era5_pipeline.config import (
    CDS_VARIABLES,
    PRESSURE_LEVELS_HPA,
    REGION_BBOX,
    validate_region,
)


def download_pressure_levels(
    region: str,
    year: int,
    months: list[int],
    out_dir: Path,
) -> Path:
    """Download ERA5 pressure-level T + geopotential from CDS.

    Skips download if output file already exists.

    Returns the path to the downloaded NetCDF file.
    """
    import cdsapi  # lazy import — only needed at runtime

    region = validate_region(region)
    out_dir.mkdir(parents=True, exist_ok=True)

    month_tag = "_".join(f"{m:02d}" for m in sorted(months))
    out_file = out_dir / f"era5_pressure_{region}_{year}_{month_tag}.nc"

    if out_file.exists():
        print(f"[skip] {out_file} already exists")
        return out_file

    bbox = REGION_BBOX.get(region)
    if bbox is None:
        raise ValueError(
            f"No bounding box for region {region!r}. "
            f"Add it to era5_pipeline.config.REGION_BBOX"
        )

    # CDS API area format: [North, West, South, East]
    request = {
        "product_type": "reanalysis",
        "variable": CDS_VARIABLES,
        "pressure_level": [str(p) for p in PRESSURE_LEVELS_HPA],
        "year": str(year),
        "month": [f"{m:02d}" for m in sorted(months)],
        "day": [f"{d:02d}" for d in range(1, 32)],
        "time": [f"{h:02d}:00" for h in range(24)],
        "area": bbox,
        "data_format": "netcdf",
    }

    print(f"[CDS] Requesting ERA5 pressure levels: region={region} year={year} months={months}")
    print(f"[CDS] Bounding box (N,W,S,E): {bbox}")
    print(f"[CDS] Output: {out_file}")

    client = cdsapi.Client()
    client.retrieve(
        "reanalysis-era5-pressure-levels",
        request,
        str(out_file),
    )

    size_mb = out_file.stat().st_size / 1e6
    print(f"[CDS] Downloaded {out_file.name} ({size_mb:.1f} MB)")
    return out_file


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download ERA5 pressure-level data (T + geopotential) via CDS API",
    )
    add_region_arg(parser)
    parser.add_argument("--year", type=int, required=True, help="Year to download")
    parser.add_argument(
        "--months",
        type=str,
        default="06,07,08",
        help="Comma-separated months (default: 06,07,08)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="Output directory for NetCDF files",
    )
    args = parser.parse_args()

    download_pressure_levels(
        region=args.region,
        year=args.year,
        months=parse_months(args.months),
        out_dir=args.out_dir,
    )


if __name__ == "__main__":
    main()
