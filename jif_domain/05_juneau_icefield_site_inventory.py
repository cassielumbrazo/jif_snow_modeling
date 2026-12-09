"""Save a dated Juneau Icefield map and inventory of model and observation sites.

Run with the jif_snow_modeling environment. Satellite imagery is cached beside
the figure output. The model inventory scans SMET output headers and endpoints.
"""

import argparse
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import textwrap
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
from PIL import Image
from pyproj import Transformer


ROOT = Path(__file__).resolve().parent
TO_UTM = Transformer.from_crs(4326, 32608, always_xy=True)
ESRI = 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer'
# EPSG:32608 kilometers. Insets keep clustered points legible on the regional map.
VIEWS = {
    'regional': (500, 6454, 573, 6540),
    'upper': (539, 6513, 557, 6531),
    'taku': (523, 6492, 555, 6510),
    'lemon': (531, 6462, 544, 6478),
}
COLORS = {
    'model': '#4cd4f1', 'radar': '#f4d447', 'pit': '#ff8a50',
    'core': '#e58cd6', 'pit25': '#bfa3ff', 'stake': '#fff0b6',
    'mass': '#8fe5ab', 'weather': '#fff', 'logger': '#f47ba8', 'gage': '#a4d7ff',
    'lc3000': '#b4eafa', 'lc1000': '#67d6a5', 'lc500': '#26bfae', 'lc250': '#017b73',
}
NAMES = {'clfg': 'CLFG · Mendenhall', 'mld4': 'MLD / MLD4',
         'lemon_creek': 'Lemon Creek Glacier'}
RADAR_SITES = ('tkg2', 'tkg3', 'tkg4', 'c161', 'dg1')
COLUMNS = ['Site / area', 'SNOWPACK outputs by forcing grid', 'Snow depth / SWE',
           'Profiles / mass balance', 'Weather / imagery / status']


def projected(lon, lat):
    return np.asarray(TO_UTM.transform(lon, lat)) / 1000


def smet_metadata(path):
    """Return the station header and time range without loading the series."""
    with path.open('rb') as stream:
        header = {}
        for raw in stream:
            line = raw.decode().strip()
            if line == '[DATA]':
                break
            if '=' in line:
                key, value = line.split('=', 1)
                header[key.strip()] = value.strip()
        first = stream.readline().split()
        stream.seek(max(0, path.stat().st_size - 16384))
        lines = stream.read().splitlines()
        if not first or not lines:
            return None
        last = lines[-1].split()
    if not {'longitude', 'latitude'} <= header.keys() or not last:
        return None
    x, y = projected(float(header['longitude']), float(header['latitude']))
    return x, y, pd.Timestamp(first[0].decode()), pd.Timestamp(last[0].decode())


def model_inventory(model_root):
    records = []
    for path in sorted(model_root.rglob('*.smet')):
        parts = path.relative_to(model_root).parts
        if parts[-2] != 'output':
            continue
        site = parts[1] if parts[0].startswith('radar_topopyscale_') else parts[0]
        meta = smet_metadata(path)
        if meta is None:
            continue
        x, y, first, last = meta
        # Exclude model archives outside the Juneau Icefield and its local stations.
        west, south, east, north = VIEWS['regional']
        if not (west < x < east and south < y < north):
            continue
        if last <= first:
            continue
        topo = re.search(r'topopyscale_(\d+)m', path.stem)
        metres = int(topo[1]) if topo else 3000 if 'hrrrak' in path.stem else 0
        records.append((site, metres, x, y, first, last))
    if not records:
        raise ValueError(f'No local SNOWPACK outputs under {model_root}')
    return pd.DataFrame(records, columns=['site', 'metres', 'x', 'y', 'start', 'end'])


def year_ranges(years):
    groups = []
    for year in sorted(set(years)):
        if groups and year == groups[-1][-1] + 1:
            groups[-1].append(year)
        else:
            groups.append([year])
    return ', '.join(str(g[0]) if len(g) == 1 else f'{g[0]}–{g[-1]}' for g in groups)


def resolution_label(metres):
    return {3000: '3 km HRRR-AK', 0: 'Other forcing'}.get(metres, f'{metres:,} m')


def model_coverage(group):
    def water_year(stamp):
        return stamp.year + (stamp.month >= 10)

    windows = []
    for metres, subset in group.groupby('metres', sort=False):
        years = [year for r in subset.itertuples()
                 for year in range(water_year(r.start), water_year(r.end) + 1)]
        windows.append((metres, year_ranges(years)))
    combined = {}
    for metres, years in sorted(windows, reverse=True):
        combined.setdefault(years, []).append(resolution_label(metres))
    return '\n'.join(f'WY {years} · {", ".join(resolutions)}'
                     for years, resolutions in combined.items())


def read_observations(data):
    radar_root = data / 'jif_radar'
    radar = pd.read_csv(radar_root / 'ml_swe_2021.csv', usecols=['east', 'north']).dropna() / 1000
    pits = pd.read_csv(radar_root / 'jif_snow_pit_sites_2021.csv')
    suspect = pits.quality_flags.fillna('').str.contains('northing_outside_study_area')
    flagged = pits[suspect].copy()
    pits = pits[~suspect].assign(x=lambda t: t.east/1000, y=lambda t: t.north/1000)

    horlings = data / 'horlings_et_al'
    core = pd.read_csv(horlings / '2024/data/Juneau_Icefield_Firn_Core_Data_2024.csv')
    pits25 = pd.read_csv(horlings / '2025/data/Juneau_Icefield_core_and_pit_2025.csv')
    stakes = pd.read_csv(horlings / '2024/data/Juneau_Icefield_Ablation_Data_2024.csv')
    pits25['kind'] = np.where(pits25.Site.str.contains(r'_C\d+$'), 'core', 'pit25')
    logger = pits25.loc[pits25.Site.eq('TKG4_2025_SP_1')].assign(Site='TKG4', kind='logger')
    pits25['Site'] = pits25.Site.str.split('_').str[0].replace({'TKG': 'TKG4'})
    observed = pd.concat([core.assign(kind='core'), pits25, stakes.assign(kind='stake'), logger],
                         ignore_index=True)
    points = observed[['Site', 'kind', 'Longitude', 'Latitude']].drop_duplicates().copy()
    points['x'], points['y'] = projected(points.Longitude.to_numpy(), points.Latitude.to_numpy())

    lemon = data / 'lemon_creek'
    mass = lemon / 'usgs/lemon_creek_sciencebase_6441de03/Glacier_Mass_Balance_Sites.zip'
    with ZipFile(mass) as archive:
        sites = pd.read_csv(archive.open('Glacier_Mass_Balance_Data_Sites.csv'))
    sites = sites[(sites.Glacier == 'LemonCreek') & (sites.Type == 'Glaciological')].copy()
    sites['x'], sites['y'] = projected(sites.longitude.to_numpy(), sites.latitude.to_numpy())
    outline = []
    for _, element in ElementTree.iterparse(lemon / 'USGS_Glacier_Boundaries.kml', events=('end',)):
        if not element.tag.endswith('}Placemark'):
            continue
        if element.findtext('{*}name') == 'LemonCreek Glacier 2021':
            for ring in element.findall('.//{*}outerBoundaryIs/{*}LinearRing/{*}coordinates'):
                lon, lat = np.array([point.split(',')[:2] for point in ring.text.split()], dtype=float).T
                outline.append(projected(lon, lat))
        element.clear()
    if not outline:
        raise ValueError('USGS Lemon Creek 2021 glacier outline not found')
    met = pd.read_csv(lemon / 'met_station/observations_full_record.csv', usecols=['time'])
    dates = pd.to_datetime(met.time, utc=True)
    return radar, pits, flagged, points, sites, outline, (dates.min(), dates.max())


def inventory_table(models, pits, flagged, met):
    lookup = {site: model_coverage(group) for site, group in models.groupby('site')}
    results = []
    pit_rows = pits.set_index('site_id')
    radar_site_ids = {name.upper() for name in RADAR_SITES}
    for site in RADAR_SITES:
        name = site.upper()
        pit = pit_rows.loc[name]
        structure = ('2021 pit density; 2024 cores, LWC and stakes; 2025 pits and cores'
                     if site == 'tkg4' else '2021 pit density / radar SWE comparison')
        coverage = lookup.pop(site, 'No archive output found')
        coverage = coverage.replace('WY 2020–2021 · 250 m', 'WY 2021 · 250 m (+ native WY 2020 spin-up)')
        results.append((name, coverage,
                        f'2021 pit · {pit.snow_depth_m:g} m; radar depth / SWE',
                        structure, 'Horlings 2025 on-glacier logger' if site == 'tkg4' else 'Radar campaign'))
    results.extend([
        ('MLD / MLD4', lookup.pop('mld4', 'No archive output found'), '2024 stake surface lowering',
         '2024 core density and LWC; 2025 cores/pits, density and temperature', 'Horlings; weather logger at TKG4 only'),
        ('CLFG · Mendenhall', lookup.pop('clfg', 'No archive output found'), 'May 2026 field depth ≈2 m',
         'Resolution sensitivity', 'Satellite context'),
        ('Lemon Creek Glacier', lookup.pop('lemon_creek', 'No archive output found'),
         'USGS seasonal snow depth/SWE; 2021 pits D, G, H',
         'USGS sites A–H, seasonal and glacier-wide mass balance, geodetic and snowline data',
         'Sentinel-2 snapshots; air forcing compared at Camp 17'),
        ('Camp 17 · Lemon Creek', 'HRRR-AK forcing comparison', '—', '—',
         f'USGS 582202134215701 · local archive {met[0]:%Y-%m-%d} to {met[1]:%Y-%m-%d}'),
        ('Lemon Creek streamgage', '—', '—', '—', 'USGS 15052000 · discharge location'),
        ('MG3 · Horlings', lookup.pop('mg3', 'No SNOWPACK output located'), '—', '2024 core density and LWC',
         'Historical Community Firn Model in Horlings archive'),
        ('NWB1 · Horlings', lookup.pop('nwb1', 'No SNOWPACK output located'), '2024 stake surface lowering',
         '2024 core density and LWC', 'Historical Community Firn Model in Horlings archive'),
    ])
    for site, coverage in lookup.items():
        weather = {
            'heen': 'Station-forced sensitivity runs in archive',
            'ppsa': 'PPSA/PPSA2 weather data and mixed-forcing runs',
            'tram': 'Mount Roberts Tram weather data and mixed-forcing runs',
        }.get(site, 'Review validation for new model site')
        results.append((site.upper(), coverage, '—', '—', weather))
    for pit in pits.itertuples():
        if pit.site_id not in radar_site_ids | {'D', 'G', 'H'}:
            depth = f'≥{pit.snow_depth_m:g} m' if 'lower_bound' in str(pit.quality_flags) else f'{pit.snow_depth_m:g} m'
            results.append((pit.site_id, '—', f'{pit.pit_date} · {depth}', '2021 snow pit',
                            f'{pit.glacier} · radar campaign'))
    for pit in flagged.itertuples():
        results.append((pit.site_id, '—', f'{pit.pit_date} · {pit.snow_depth_m:g} m', '2021 snow pit',
                        'Archived coordinate flagged; omitted from map'))
    results.append(('Juneau Airport', '—', '—', '—', 'PAJN station archive; input to USGS benchmark work'))
    return pd.DataFrame(results, columns=COLUMNS)


def satellite(bounds, pixels, cache):
    west, south, east, north = bounds
    params = dict(bbox=','.join(str(round(km * 1000)) for km in bounds), bboxSR=32608,
                  imageSR=32608, size=f'{pixels},{round(pixels*(north-south)/(east-west))}',
                  format='jpg', f='json')
    query = urlencode(params)
    key = hashlib.sha256(query.encode()).hexdigest()[:16]
    image_path, metadata_path = cache / f'{key}.jpg', cache / f'{key}.json'
    if not (image_path.exists() and metadata_path.exists()):
        with urlopen(f'{ESRI}/export?{query}', timeout=60) as response:
            metadata = json.load(response)
        if 'error' in metadata:
            raise RuntimeError(metadata['error'])
        with urlopen(metadata['href'], timeout=60) as response:
            payload = response.read()
        with Image.open(io.BytesIO(payload)) as image:
            image.verify()
        cache.mkdir(exist_ok=True)
        image_path.write_bytes(payload)
        metadata_path.write_text(json.dumps(metadata))
    extent = json.loads(metadata_path.read_text())['extent']
    with Image.open(image_path) as image:
        rgb = np.asarray(image.convert('RGB'))
    return rgb, [extent[key] / 1000 for key in ('xmin', 'xmax', 'ymin', 'ymax')]


def plot_map(ax, view, models, observations, cache):
    radar, pits, _, horlings, mass, outline, _ = observations
    bounds = VIEWS[view]
    west, south, east, north = bounds
    regional = view == 'regional'
    image, extent = satellite(bounds, 1700 if regional else 1020, cache)
    ax.imshow(image, extent=extent, origin='upper')
    ax.set(xlim=(west, east), ylim=(south, north), aspect='equal')
    ax.set_xticks(np.arange(np.ceil(west/(10 if regional else 5))*(10 if regional else 5),
                            east, 10 if regional else 5))
    ax.set_yticks(np.arange(np.ceil(south/(10 if regional else 5))*(10 if regional else 5),
                            north, 10 if regional else 5))
    ax.ticklabel_format(style='plain', useOffset=False)
    ax.tick_params(labelsize=8)
    if regional:
        ax.set(xlabel='UTM 8N easting (km)', ylabel='UTM 8N northing (km)')
    ax.scatter(radar.east, radar.north, s=1.2, color=COLORS['radar'], alpha=.42,
               linewidths=0, rasterized=True, zorder=2)
    for x, y in outline:
        ax.plot(x, y, ls='--', lw=.9, color='#f8fafc', zorder=3,
                path_effects=[pe.withStroke(linewidth=1.8, foreground='#286a78')])

    def points(x, y, kind, marker, size, zorder):
        ax.scatter(x, y, s=size, c=COLORS[kind], marker=marker,
                   linewidth=.75, edgecolor='#152c3b', zorder=zorder)

    lemon = models[models.site.eq('lemon_creek')].drop_duplicates(['metres', 'x', 'y'])
    for metres, group in lemon.groupby('metres'):
        kind = f'lc{metres}' if f'lc{metres}' in COLORS else 'model'
        points(group.x, group.y, kind, 's', {3000: 39, 1000: 28, 500: 18, 250: 12}.get(metres, 14), 4)
    points(mass.x, mass.y, 'mass', 'D', 37, 6)
    primary = models[~models.site.eq('lemon_creek')]
    unique = primary.assign(x=primary.x.round(2), y=primary.y.round(2)).drop_duplicates(['site', 'x', 'y'])
    points(unique.x, unique.y, 'model', 'X', 77 if regional else 85, 6)
    points(pits.x, pits.y, 'pit', '^', 51, 7)
    for kind, marker, size in [('core', 'o', 38), ('pit25', 'v', 39), ('stake', 'P', 49)]:
        subset = horlings[horlings.kind.eq(kind)]
        points(subset.x, subset.y, kind, marker, size, 8)

    logger = horlings[horlings.kind.eq('logger')]
    points(logger.x, logger.y, 'logger', '*', 90, 9)
    met_x, met_y = projected(-134.365919, 58.367311)
    gage_x, gage_y = projected(-134.420833, 58.391667)
    airport_x, airport_y = projected(-134.56401, 58.3566)
    points([met_x, airport_x], [met_y, airport_y], 'weather', '*', 154, 9)
    points([gage_x], [gage_y], 'gage', 'h', 70, 9)

    def label(name, x, y, shift=(6, 6), color='white', size=9, leader=False):
        if not (west < x < east and south < y < north):
            return
        ax.annotate(name, (x, y), xytext=shift, textcoords='offset points',
                    ha='left' if shift[0] >= 0 else 'right',
                    va='bottom' if shift[1] >= 0 else 'top', fontsize=size,
                    color=color, weight='bold', zorder=11,
                    path_effects=[pe.withStroke(linewidth=2.8, foreground='#152c3b')],
                    arrowprops=dict(arrowstyle='-', color='#152c3b', lw=.65) if leader else None)

    site_position = primary.groupby('site')[['x', 'y']].median()
    top_names = {'mld4': (8, 7), 'clfg': (-7, 8), 'tkg4': (7, 8), 'heen': (8, 5),
                 'tram': (8, 6), 'ppsa': (-7, 8), 'tkg2': (-8, 8), 'tkg3': (8, 8),
                 'c161': (-6, -7), 'dg1': (7, -8)}
    if regional:
        for site, position in site_position.iterrows():
            label(NAMES.get(site, site.upper()), position.x, position.y, top_names.get(site, (6, 6)))
        label('Camp 17', met_x, met_y, (8, -8))
        label('Juneau Airport', airport_x, airport_y, (-7, -8))
        for title, lon, lat in [('Taku Glacier', -134.11, 58.57),
                                ('Herbert Glacier', -134.62, 58.57),
                                ('Lemon Creek Glacier', -134.29, 58.42)]:
            label(title, *projected(lon, lat), size=9)
        for name in ('upper', 'taku', 'lemon'):
            x0, y0, x1, y1 = VIEWS[name]
            ax.plot([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], color='white', lw=.7,
                    ls=':', zorder=4, path_effects=[pe.withStroke(linewidth=1.3, foreground='#152c3b')])
    elif view in {'upper', 'taku'}:
        for site, position in site_position.iterrows():
            label(NAMES.get(site, site.upper()), position.x, position.y, top_names.get(site, (6, 6)))
        for name, group in horlings.groupby('Site'):
            if name not in {'MLD', 'TKG4'}:
                label(name, group.x.median(), group.y.median(), (-8, 8), leader=True)
        for pit in pits.itertuples():
            if pit.site_id.lower() not in RADAR_SITES and pit.site_id not in {'D', 'G', 'H'}:
                label(pit.site_id, pit.x, pit.y, (6, -5), size=8)
        if view == 'taku' and not logger.empty:
            label('2025 TKG4 logger', logger.x.median(), logger.y.median(), (9, -14), size=8, leader=True)
    else:
        offsets = {'A': (-8, 5), 'B': (8, 6), 'C': (8, 6), 'D': (7, 7),
                   'E': (10, 8), 'F': (10, -10), 'G': (-8, -11), 'H': (10, -8)}
        for site in mass.itertuples():
            label(site.site_name, site.x, site.y, offsets[site.site_name], size=8, leader=True)
        label('Camp 17 met station', met_x, met_y, (-10, 10), leader=True)
        label('Lemon Creek streamgage', gage_x, gage_y, (-8, -9), leader=True)
    scale = {'regional': 10, 'taku': 5, 'upper': 3, 'lemon': 2}[view]
    x0, y0 = west + .045*(east-west), south + .055*(north-south)
    ax.plot([x0, x0 + scale], [y0, y0], color='white', lw=2.5, zorder=10,
            path_effects=[pe.withStroke(linewidth=4, foreground='#152c3b')])
    label(f'{scale} km', x0, y0, (0, 4), size=8)
    if regional:
        ax.annotate('N', xy=(.945, .955), xytext=(.945, .9), xycoords='axes fraction',
                    ha='center', va='center', color='white', weight='bold',
                    arrowprops=dict(arrowstyle='-|>', color='white', lw=1.5),
                    path_effects=[pe.withStroke(linewidth=2.5, foreground='#152c3b')])
    ax.text(.99, .012, 'Imagery © Esri and contributors', transform=ax.transAxes, ha='right',
            va='bottom', color='white', fontsize=7, zorder=10,
            path_effects=[pe.withStroke(linewidth=2.5, foreground='#152c3b')])


def draw_report(models, observations, table, date, cache):
    widths = [23, 42, 35, 48, 42]
    table_rows = []
    row_heights = []
    for row in table.itertuples(index=False, name=None):
        wrapped = ['\n'.join(textwrap.fill(line, width) for line in value.splitlines())
                   for value, width in zip(row, widths)]
        table_rows.append(wrapped)
        row_heights.append(max(value.count('\n') + 1 for value in wrapped) + .9)
    table_height = .20 * (sum(row_heights) + 2)
    fig = plt.figure(figsize=(22, 16 + table_height), layout='constrained', facecolor='#f5f8fa')
    grid = fig.add_gridspec(3, 1, height_ratios=[13.6, 1.95, table_height])
    maps = grid[0].subgridspec(3, 2, width_ratios=[1.45, 1])
    axes = {
        'regional': fig.add_subplot(maps[:, 0]), 'upper': fig.add_subplot(maps[0, 1]),
        'taku': fig.add_subplot(maps[1, 1]), 'lemon': fig.add_subplot(maps[2, 1]),
    }
    titles = {'regional': 'Juneau Icefield and local stations', 'upper': 'Matthes–Llewellyn Divide',
              'taku': 'Taku Glacier campaign sites', 'lemon': 'Lemon Creek Glacier and Camp 17'}
    for view, ax in axes.items():
        plot_map(ax, view, models, observations, cache)
        ax.set_title(titles[view], loc='left', fontsize=13, fontweight='bold', color='#172c3b')

    legend_ax = fig.add_subplot(grid[1])
    legend_ax.axis('off')
    items = [
        ('model', 'X', 'SNOWPACK point · archived model header'),
        ('lc3000', 's', 'Lemon Creek · 3 km native HRRR-AK cell center'),
        ('lc1000', 's', 'Lemon Creek · 1,000 m TopoPyScale cell center'),
        ('lc500', 's', 'Lemon Creek · 500 m TopoPyScale cell center'),
        ('lc250', 's', 'Lemon Creek · 250 m TopoPyScale cell center'),
        ('radar', '.', '2021 airborne radar depth and SWE · sample tracks'),
        ('pit', '^', '2021 field snow pit · radar campaign'),
        ('core', 'o', 'Horlings 2024/25 · firn core location'),
        ('pit25', 'v', 'Horlings 2025 · snow pit location'),
        ('stake', 'P', 'Horlings 2024 · ablation stake location'),
        ('mass', 'D', 'USGS Lemon Creek · glaciological site A–H'),
        ('weather', '*', 'Camp 17 / Juneau Airport weather station'),
        ('logger', '*', 'Horlings 2025 · TKG4 logger (instrumented pit proxy)'),
        ('gage', 'h', 'USGS Lemon Creek streamgage'),
    ]
    handles = [Line2D([], [], linestyle='none', marker=marker, markersize=9,
                      markerfacecolor=COLORS[kind], markeredgecolor='#152c3b', label=label)
               for kind, marker, label in items]
    handles.append(Line2D([], [], color='#286a78', ls='--', label='USGS Lemon Creek · 2021 boundary'))
    legend_ax.legend(handles=handles, loc='upper center', ncols=4, frameon=False,
                     columnspacing=1.7, fontsize=10)
    legend_ax.text(.01, .05, 'Sources  ·  Local SNOWPACK SMET archive  /  JIF 2021 radar and pit inventory  /  '
                   'Horlings Arctic Data Center DOIs 10.18739/A2RX93G3P and 10.18739/A2959C94M  /  '
                   'USGS Benchmark Glacier v10 and stations 582202134215701, 15052000  /  Esri World Imagery',
                   transform=legend_ax.transAxes, fontsize=9, color='#3a5060')

    ax = fig.add_subplot(grid[2])
    ax.axis('off')
    ax.text(0, .995, 'Model and validation inventory', transform=ax.transAxes,
            va='top', size=16, color='#172c3b', weight='bold')
    ax.text(0, .951, 'Water years indicate the span touched by archived outputs; partial runs and '
            'spin-up can occur within those spans. An em dash means no comparison listed.',
            transform=ax.transAxes, va='top', fontsize=9, color='#3a5060')
    rendered = ax.table(cellText=table_rows, colLabels=COLUMNS, cellLoc='left', colLoc='left',
                        colWidths=[.135, .245, .175, .24, .205], bbox=[0, 0, 1, .91])
    rendered.auto_set_font_size(False)
    rendered.set_fontsize(9.3)
    heights = [2.0, *row_heights]
    for (row, column), cell in rendered.get_celld().items():
        cell.set_height(.91 * heights[row] / sum(heights))
        cell.PAD = .025
        cell.set_edgecolor('#e1e9ef')
        cell.set_facecolor('#203a4d' if row == 0 else '#fff' if row % 2 else '#edf3f7')
        cell.get_text().set_color('#fff' if row == 0 else '#172c3b')
        if row == 0 or column == 0:
            cell.get_text().set_weight('bold')

    fig.suptitle(f'Juneau Icefield · model and observation inventory    |    {date:%d %B %Y}',
                 fontsize=23, fontweight='bold', color='#162c3c')
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hydrology-root', type=Path, default=Path('/hdd/snow_hydrology'))
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'figures')
    args = parser.parse_args()
    date = datetime.now(ZoneInfo('America/Juneau')).date()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    models = model_inventory(args.hydrology_root / 'models/run_snowpack/sites')
    observations = read_observations(args.hydrology_root / 'jif_data')
    table = inventory_table(models, observations[1], observations[2], observations[-1])
    prefix = args.output_dir / f'juneau_icefield_site_inventory_{date.isoformat()}'
    fig = draw_report(models, observations, table, date, args.output_dir / '.site_inventory_basemaps')
    for extension in ('.pdf', '.png'):
        fig.savefig(prefix.with_suffix(extension), dpi=170, facecolor=fig.get_facecolor())
    plt.close(fig)
    table.to_csv(prefix.with_suffix('.csv'), index=False)
    print(table.to_string(index=False))
    print(f'Wrote {prefix}.[pdf,png,csv]')


if __name__ == '__main__':
    main()
