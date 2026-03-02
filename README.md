# era5-pipeline

ERA5 pressure-level downscaling (TopoSCALE) for glacier albedo analysis.

Pipeline: **CDS download → TopoSCALE interpolation → rain/snow partition → DuckDB ingestion**.

## Install

```bash
pip install -e .
```

## CLI commands

```bash
era5-download    --region 02-03 --year 2023 --months 06,07,08 --out-dir /db/era5
era5-interpolate --era5-nc file.nc --db modis.duckdb --region 02-03 --out-csv temp.csv
era5-partition   --temperature-csv temp.csv --era5land-csv precip.csv --out-csv part.csv
era5-ingest      --db modis.duckdb --temperature-csv temp.csv --partition-csv part.csv
```

## Library usage

```python
from era5_pipeline.download import download_pressure_levels
from era5_pipeline.toposcale import interpolate_temperature
from era5_pipeline.partition import partition_rain_snow
from era5_pipeline.ingest import ingest_era5
```

## Reference

- Fiddes & Gruber (2014), GMD 7, 387-405 — TopoSCALE method
- Fiddes et al. (2022), GMD 15, 1753-1768 — TopoCLIM validation
