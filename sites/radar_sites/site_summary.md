# Radar-site summary

## Site metadata

Coordinates below locate the model points; all except TKG4 coincide with the pits. “Site/model elevation” is the configured recorded elevation, not an independently verified ground truth. Pit and radar horizontal datum is provisionally EPSG:32608; vertical datum is unconfirmed. HRRR-AK orography varies with time, so its full forcing-period range and the corresponding temperature-correction range are shown.

| Site | Model latitude (°N) | Model longitude (°E) | Site/model elevation (m) | Pit elevation (m) | HRRR-AK elevation range (m) | TA correction range (K) | Pit collection date | Radar collection date | Pit → nearest radar sample (m) | Model → pit (m) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TKG2 | 58.688654 | -134.382797 | 1326 | 1326 | 1228.6–1300.2 | -0.58 to -0.15 | 2021-07-15 | Unresolved (campaign: 2021-07-09–15) | 1.8 | 0.0 |
| TKG3 | 58.656386 | -134.277751 | 1203 | 1203 | 1078.6–1156.2 | -0.75 to -0.28 | 2021-07-09 | 2021-07-13 | 6.4 | 0.0 |
| C161 | 58.632957 | -134.418588 | 1483 | 1483 | 1516.2–1533.4 | +0.20 to +0.30 | 2021-07-15 | 2021-07-15 | 23.3 | 0.0 |
| TKG4 | 58.634470 | -134.237080 | 1120 | 1067 | 995.6–1055.8 | -0.75 to -0.39 | 2021-07-07 depth; 2021-07-08 SWE | 2021-07-13 | 16.0 | 8.3 |
| DG1 | 58.617588 | -134.130047 | 1018 | 1018 | 1003.4–1041.8 | -0.09 to +0.14 | 2021-07-10 | Unresolved (campaign: 2021-07-09–15) | 11.1 | 0.0 |

Distances are horizontal UTM distances to the nearest **recorded radar sample**, not a perpendicular distance to an inferred continuous track. They use all finite radar coordinates. A small distance does not establish matching elevation, acquisition date, or independent samples. The comparison uses a separate 500 m pit-centered radar footprint and reports its radius sensitivity.

TKG4 depth was observed on July 7 and density/SWE on July 8; its radar date is July 13. TKG3's archived July 9 pit date differs from the supplied Table 1 ground-truth date. TKG2 and DG1 radar dates remain unresolved; their campaign window is not an exact acquisition date.

Regenerate this table with `python sites/radar_sites/scripts/site_metadata.py` after changing site metadata.


## Completed simulations

Coverage is the same at TKG2, TKG3, C161, TKG4, and DG1.

| Forcing | Resolution | SNOWPACK coverage |
| --- | ---: | --- |
| Native HRRR-AK, raw and site lapse-rate variants | 3 km | Continuous WY2019–WY2026 |
| Continuous TopoPyScale | 1,000 m | WY2019–WY2026 |
| Continuous TopoPyScale | 500 m | WY2019–WY2026 |
| TopoPyScale with native WY2020 spin-up | 1,000 m, 500 m, 250 m | WY2021 downscaled forcing |

The continuous native runs start from empty profiles on October 1, 2018 UTC
and end September 30, 2026 at 23:00 UTC. Available values from the original
stored UTM forcing are preserved. Native archive cells supply WY2019 and other
missing hours or values, with hourly APCP in the extended portions. The
campaign runner and the verification report are under
`/hdd/snow_hydrology/models/run_snowpack/sites/` as
`run_radar_native_WY2019-WY2026.py` and
`radar_native_WY2019-WY2026_verified.json`.

The new continuous TopoPyScale runs start October 1, 2018 UTC from empty
profiles, use downscaled forcing throughout, and end September 30, 2026.
Their daily SMET and PRO outputs, configurations, and a verified cell manifest
are under
`/hdd/snow_hydrology/models/run_snowpack/sites/radar_topopyscale_WY2019-WY2026/`.

- [WY2019–WY2026 all-site depth comparison](08_radar_sites_topopyscale_WY2019-WY2026.ipynb)
- [TKG4 and C161 layer age and density](09_radar_site_topopyscale_stratigraphy_WY2019-WY2026.ipynb)
- [Native lapse-rate TKG4 stratigraphy](07_tkg4_firn_stratigraphy_WY2019-WY2026.ipynb)
- [Historical native TKG4 stratigraphy](07_tkg4_firn_stratigraphy_WY2020-WY2026.ipynb)
- [TKG4 carryover and forcing comparison](10_tkg4_native_vs_topopyscale_carryover.ipynb)

## Shared workflow and model locations

All five radar sites (DG1, TKG4, TKG3, TKG2, and C161) use the same workflow:

- [Review forcing and site elevations](01_review_radar_site_forcing.ipynb).
- [Compare model depth/SWE with pits and radar](02_compare_model_pit_radar_WY2021.ipynb).
- [Compare bulk snow density](03_compare_bulk_snow_density_WY2021.ipynb).
- [Compare WY2021 SNOWPACK forcing](05_compare_WY2021_topopyscale_forcing.ipynb) for raw HRRR-AK and the 1,000 m and 500 m TopoPyScale cells. The [run script](scripts/run_topopyscale_WY2021.py) replays the raw WY2020 spin-up for both resolutions.
- Prepare or reuse forcing with [the forcing script](scripts/prepare_radar_site_forcing.py) and run simulations with [the batch runner](scripts/run_radar_sites.py).

Inputs, configurations, logs, and results remain outside this repository at
`/hdd/snow_hydrology/models/run_snowpack/sites/<site>/`, where `<site>` is
`dg1`, `tkg4`, `tkg3`, `tkg2`, or `c161`. Each has raw and lapse-rate variants
for WY2019–WY2026. The superseded radar WY2020–WY2026 files were removed after
comparison over 61,320 common hourly records per pair. From WY2021 onward,
the maximum absolute difference across the ten pairs was 0.07 m in snow
depth and 43.13 mm water equivalent in SWE.

DG1 is the Demorest Branch pit on Taku Glacier, with a recorded elevation of
1,018 m and archived pit date of 10 July 2021. Its radar date remains unresolved.
TKG4 retains its established model point and configuration; the table above
records the pit/model elevation difference and separation explicitly.

The repository retains `sites/mld4/` and `sites/tkg4/` for their older forcing
and analysis notebooks. Other radar-site notes are consolidated here.
