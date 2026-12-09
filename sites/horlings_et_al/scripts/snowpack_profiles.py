"""Shared Horlings SNOWPACK run paths and depth-interval sampling."""

from datetime import datetime
import mmap

import numpy as np
import pandas as pd


def run_paths(model_root):
    """Return forcing and summary paths for the six complete runs."""
    period = 'WY2019-WY2026'
    runs = {}
    for site, model_site in [('TKG4', 'tkg4'), ('MLD', 'mld4')]:
        for spacing in (3000, 1000, 500):
            base = model_root / model_site
            prefix = 'hrrrak' if spacing == 3000 else f'topopyscale_{spacing}m'
            stem = f'{prefix}_{model_site}_{period}'
            if spacing == 3000:
                input_folder = base / 'input'
                if site == 'TKG4':
                    input_folder /= f'hrrrak_{period}'
            else:
                base = (model_root / f'radar_topopyscale_{period}' / 'tkg4' if site == 'TKG4'
                        else base / 'retries/30min')
                input_folder = base / 'input'
            runs[site, spacing] = (
                input_folder / f'{stem}.smet',
                base / 'output' / f'{stem}_heatflux_soiltemp_zero.smet',
            )
    return runs


pro_fields = {b'0501': 'height', b'0502': 'Density', b'0503': 'Temperature', b'0506': 'LWC_pct'}
marker = b'\n0500,'


def _profile_offset(mapped, when, low, high):
    # Find the first profile at or after the target without scanning multi-GB output files.
    target = when.to_pydatetime()
    while low < high:
        mid = (low + high) // 2
        offset = mapped.find(marker, mid)
        if offset < 0:
            high = mid
            continue
        start = offset + len(marker)
        stamp = datetime.strptime(mapped[start:start+19].decode(), '%d.%m.%Y %H:%M:%S')
        if stamp < target:
            low = mid + 1
        else:
            high = mid
    offset = mapped.find(marker, low)
    if offset < 0 or mapped[offset+len(marker):offset+len(marker)+19] != when.strftime('%d.%m.%Y %H:%M:%S').encode():
        raise ValueError(f'Missing PRO snapshot at {when}')
    return offset


def _read_fields(mapped, offset, when, codes):
    fields = {}
    start = mapped.find(b'\n', offset + len(marker)) + 1
    while start < len(mapped) and len(fields) < len(codes):
        code = mapped[start:start+4]
        if code == b'0500':
            break
        end = mapped.find(b'\n', start)
        if end < 0:
            end = len(mapped)
        if code in codes:
            _, count, values = mapped[start:end].split(b',', 2)
            data = np.fromstring(values, sep=',')
            if len(data) != int(count):
                raise ValueError(f'PRO field length mismatch for {code} at {when}')
            data[data <= -999] = np.nan
            fields[codes[code]] = data
        start = end + 1
    return fields


def profile_at(mapped, when):
    start = mapped.find(b'[DATA]')
    if start < 0:
        raise ValueError('No PRO data section')
    offset = _profile_offset(mapped, when, start, len(mapped))
    fields = _read_fields(mapped, offset, when, pro_fields)
    z = fields['height'] / 100
    lower = np.r_[0, z[:-1]]
    snow = z > 0
    if not snow.any():
        return pd.DataFrame(columns=['Top', 'Bottom', 'Density', 'Temperature', 'LWC_pct'])
    geometry = pd.DataFrame({'Top': z[-1] - z[snow],
                             'Bottom': z[-1] - np.maximum(lower[snow], 0)})
    for field in ('Density', 'Temperature', 'LWC_pct'):
        if field not in fields or len(fields[field]) != len(z):
            raise ValueError(f'Missing or inconsistent {field} layers at {when}')
        geometry[field] = fields[field][snow]
    return geometry.sort_values('Top')


def seasonal_depths(path, times):
    """Return daily depth above the highest layer deposited in an earlier water year."""
    times = pd.DatetimeIndex(times)
    codes = {b'0501': 'height', b'0505': 'age'}
    rows = []
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
        start = mapped.find(b'[DATA]')
        if start < 0 or b'0505,nElems,element age (days)' not in mapped[:start]:
            raise ValueError(f'Expected SNOWPACK layer ages in {path}')
        low, high = start, len(mapped)
        previous_stride = 0
        for when in times:
            # Start near the previous day's profile and extend the bracket if needed.
            upper = min(high, low + 2 * previous_stride) if previous_stride else high
            end_marker = mapped.find(marker, upper) if upper < high else -1
            while end_marker >= 0:
                stamp_start = end_marker + len(marker)
                stamp = datetime.strptime(mapped[stamp_start:stamp_start+19].decode(), '%d.%m.%Y %H:%M:%S')
                if stamp >= when:
                    break
                upper = min(high, upper + 2 * previous_stride)
                end_marker = mapped.find(marker, upper) if upper < high else -1
            offset = _profile_offset(mapped, when, low, upper if end_marker >= 0 else high)
            previous_stride = offset - low + 1
            low = offset + 1
            fields = _read_fields(mapped, offset, when, codes)
            z = fields['height'] / 100
            snow = z > 0
            if snow.any():
                ages = fields.get('age')
                if ages is None or len(ages) != len(z) or not np.isfinite(ages[snow]).all():
                    raise ValueError(f'Invalid snow layer ages in {path} at {when}')
                boundary = pd.Timestamp(when.year - int(when.month < 10), 10, 1)
                elapsed_days = (when - boundary) / pd.Timedelta(days=1)
                older = snow & (ages > elapsed_days)
                total = z[snow].max()
                older_top = z[older].max() if older.any() else 0
                rows.append((total, total - older_top))
            else:
                rows.append((0., 0.))
    return pd.DataFrame(rows, index=times, columns=['Profile_height_m', 'Seasonal_depth_m'])


def interval_mean(layers, tops, bottoms, variable):
    overlap = np.maximum(0, np.minimum(bottoms[:, None], layers['Bottom'].to_numpy(dtype=float))
                         - np.maximum(tops[:, None], layers['Top'].to_numpy(dtype=float)))
    values = layers[variable].to_numpy(dtype=float)
    valid = np.isfinite(values)
    used = overlap[:, valid]
    thickness = used.sum(axis=1)
    complete = np.isclose(thickness, bottoms - tops, rtol=0, atol=1e-6) & (thickness > 0)
    result = np.full(len(tops), np.nan)
    result[complete] = (used[complete] @ values[valid]) / thickness[complete]
    return result
