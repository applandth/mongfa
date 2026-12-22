"""World weather grid for the Mongfa app (runs on GitHub Actions every 6 hours, writes wx/world.json).
One server download for everyone instead of every phone asking Open-Meteo itself (free tier: 10,000 calls a day per IP).
Grid every 7.5 deg (22 x 48 points), 48 h every 3 h, heights 250/300/500/700/850 hPa + ground. Keys match the app (prototype/wx.js):
pm sea-level pressure hPa, cc cloud % (cl/cm/ch = low/mid/high cloud %), pr rain mm/h, t<lv> temperature C, u<lv>/v<lv> wind km/h (towards).
Level 1000 = ground (2 m temperature, 10 m wind). Data: Open-Meteo (CC BY 4.0).
Cost (Open-Meteo counts points x max(1, variables/10)): 1056 points x 23 variables = ~2,429 calls a run,
~9,715 a day at 4 runs (free: 10,000/day, 5,000/hour, 600/min); paced to 450 calls a minute, so a run takes ~5 min.
Also writes wx/tle.txt: satellite orbits from CelesTrak (groups stations + visual), read by the app before CelesTrak itself."""
import json, math, os, sys, time, urllib.request, urllib.error

ST, LA0, LO0 = 7.5, -75.0, -180.0
NY, NX = int(157.5 / ST) + 1, int(round(360 / ST))
LV = [250, 300, 500, 700, 850, 1000]
VARS = ['pressure_msl', 'cloud_cover_low', 'cloud_cover_mid', 'cloud_cover_high', 'precipitation', 'temperature_2m', 'wind_speed_10m', 'wind_direction_10m']
for l in LV[:-1]:
    VARS += [f'wind_speed_{l}hPa', f'wind_direction_{l}hPa', f'temperature_{l}hPa']
CH = 48  # points per request (one row of the grid)

def get(url):
    for a in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            body = e.read()[:300].decode('utf-8', 'replace')
            if 'daily' in body.lower() or 'hourly' in body.lower():  # waiting a minute will not help: keep the old file
                raise SystemExit('Open-Meteo limit reached: ' + body)
            print('429, waiting 65 s', body)
            time.sleep(65)
        except Exception as e:  # network hiccup
            print('retry', e)
            time.sleep(10)
    raise SystemExit('Open-Meteo kept refusing')

locs = [(LA0 + j * ST, LO0 + i * ST) for j in range(NY) for i in range(NX)]
res, used = [], []
w = max(1, len(VARS) / 10) * CH
print(len(VARS), 'variables,', len(locs), 'points, ~', round(w * math.ceil(len(locs) / CH)), 'Open-Meteo calls')
for k in range(0, len(locs), CH):
    now = time.time()
    used = [x for x in used if now - x[0] < 60]
    if sum(x[1] for x in used) + w > 450:
        time.sleep(61 - (now - used[0][0]))
        used = []
    part = locs[k:k + CH]
    url = ('https://api.open-meteo.com/v1/forecast?latitude=' + ','.join(f'{a:g}' for a, o in part) +
           '&longitude=' + ','.join(f'{o:g}' for a, o in part) + '&hourly=' + ','.join(VARS) +
           '&forecast_hours=48&temporal_resolution=hourly_3&wind_speed_unit=kmh&timeformat=unixtime&timezone=GMT')
    j = get(url)
    used.append((time.time(), w))
    res += [x['hourly'] for x in (j if isinstance(j, list) else [j])]
    print(k + len(part), '/', len(locs))

t = res[0]['time']
nt, N = len(t), NY * NX
v = {}
def put(key, f):
    a = []
    for ti in range(nt):
        for q in range(N):
            x = f(res[q], ti)
            if x is None or (isinstance(x, float) and math.isnan(x)):
                x = a[-1] if a else 0
            a.append(x)
    v[key] = a
put('pm', lambda h, i: None if h['pressure_msl'][i] is None else round(h['pressure_msl'][i], 1))
def ccs(h, i):  # total cloud from the 3 layers (random overlap): asking total too would cost one more variable
    a = [h[k][i] for k in ('cloud_cover_low', 'cloud_cover_mid', 'cloud_cover_high')]
    if any(x is None for x in a):
        return None
    return round(100 * (1 - (1 - a[0] / 100) * (1 - a[1] / 100) * (1 - a[2] / 100)))
put('cc', ccs)
put('cl', lambda h, i: h['cloud_cover_low'][i])
put('cm', lambda h, i: h['cloud_cover_mid'][i])
put('ch', lambda h, i: h['cloud_cover_high'][i])
put('pr', lambda h, i: None if h['precipitation'][i] is None else round(h['precipitation'][i] / 3, 1))
for l in LV:
    T, S, D = (('temperature_2m', 'wind_speed_10m', 'wind_direction_10m') if l == 1000 else
               (f'temperature_{l}hPa', f'wind_speed_{l}hPa', f'wind_direction_{l}hPa'))
    put(f't{l}', lambda h, i, T=T: None if h[T][i] is None else round(h[T][i]))
    def uv(h, i, c, S=S, D=D):
        s, d = h[S][i], h[D][i]
        if s is None or d is None:
            return None
        to = math.radians(d + 180)
        return round(s * (math.cos(to) if c else math.sin(to)))
    put(f'u{l}', lambda h, i, uv=uv: uv(h, i, 0))
    put(f'v{l}', lambda h, i, uv=uv: uv(h, i, 1))
pack = {'at': int(time.time() * 1000), 't0': t[0] * 1000, 'dt': (t[1] - t[0]) * 1000, 'nt': nt, 'la0': LA0, 'lo0': LO0,
        'st': ST, 'ny': NY, 'nx': NX, 'v': v, 'lv': LV, 'glob': True, 'src': 'Open-Meteo (CC BY 4.0)'}
os.makedirs('wx', exist_ok=True)
with open('wx/world.json', 'w') as f:
    json.dump(pack, f, separators=(',', ':'))
print('wrote wx/world.json', os.path.getsize('wx/world.json'), 'bytes')

# ---- satellite orbits (the app's sky view): CelesTrak blocks phones that ask too often (HTTP 403), so the site keeps a copy ----
def tle_group(g):
    req = urllib.request.Request('https://celestrak.org/NORAD/elements/gp.php?GROUP=' + g + '&FORMAT=tle',
                                 headers={'User-Agent': 'mongfa-wx (GitHub Actions)'})
    with urllib.request.urlopen(req, timeout=60) as r:
        L = [x.rstrip() for x in r.read().decode('utf-8', 'replace').splitlines() if x.strip()]
    out, i = [], 0
    while i + 2 < len(L):
        if L[i + 1].startswith('1 ') and L[i + 2].startswith('2 '):
            out.append((L[i].strip(), L[i + 1], L[i + 2]))
            i += 3
        else:
            i += 1
    return out
try:
    seen, tle = set(), []
    for g in ('stations', 'visual'):
        for t in tle_group(g):
            if t[1][2:7] not in seen:
                seen.add(t[1][2:7])
                tle.append(t)
    if len(tle) < 20:
        raise ValueError('only %d satellites' % len(tle))
    with open('wx/tle.txt', 'w', newline='\n') as f:
        f.write('\n'.join('\n'.join(t) for t in tle) + '\n')
    print('wrote wx/tle.txt', len(tle), 'satellites')
except Exception as e:  # keep the old file; the weather file is still good
    print('TLE not updated:', e, file=sys.stderr)
