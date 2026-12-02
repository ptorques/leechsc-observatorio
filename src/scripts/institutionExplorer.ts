// Client side of <InstitutionExplorer>: map + searchable ranking of the Brazilian
// institutions that coauthor with China; clicking one shows its fields (radar)
// and its Chinese partners (bubbles). Mounted when the figure scrolls into view.
import type { InstitutionData } from '../data/brChinaScience';
import { alpha, baseOption, mix, mountChart, readTokens, registerMap, tooltip, type ChartInstance, type Tokens } from '../lib/charts';
import { fmt } from '../lib/format';
import type { Params } from '../charts/types';


const norm = (s: string) =>
  s
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase();
/**
 * Packs circles (radii proportional to `sizes`) around the center of a W × H box,
 * largest first, each at the first free spot on a spiral; then scales the radii so
 * the whole pack fits the box. Deterministic, so a choice always looks the same.
 */
function pack(sizes: number[], W: number, H: number, gap = 2) {
  const pad = 6;
  // first guess: circles cover about 45% of the box
  let k = Math.sqrt((0.45 * W * H) / (Math.PI * sizes.reduce((a, s) => a + s * s, 0) || 1));
  let out: { x: number; y: number; r: number }[] = [];
  for (let attempt = 0; attempt < 6; attempt++) {
    out = [];
    for (const s of sizes) {
      const r = Math.max(4, s * k);
      let spot = { x: W / 2, y: H / 2 };
      search: for (let d = 0; d < Math.max(W, H); d += 2) {
        const steps = Math.max(1, Math.round(d / 3));
        for (let j = 0; j < steps; j++) {
          const a = (2 * Math.PI * j) / steps;
          const c = { x: W / 2 + d * Math.cos(a) * (W / H), y: H / 2 + d * Math.sin(a) };
          if (out.every((o) => Math.hypot(o.x - c.x, o.y - c.y) >= o.r + r + gap)) {
            spot = c;
            break search;
          }
        }
      }
      out.push({ ...spot, r });
    }
    const x0 = Math.min(...out.map((o) => o.x - o.r));
    const x1 = Math.max(...out.map((o) => o.x + o.r));
    const y0 = Math.min(...out.map((o) => o.y - o.r));
    const y1 = Math.max(...out.map((o) => o.y + o.r));
    const fit = Math.min((W - 2 * pad) / (x1 - x0), (H - 2 * pad) / (y1 - y0));
    if (fit >= 1) {
      // center the pack in the box
      const [dx, dy] = [W / 2 - (x0 + x1) / 2, H / 2 - (y0 + y1) / 2];
      return out.map((o) => ({ x: o.x + dx, y: o.y + dy, r: o.r }));
    }
    k *= fit * 0.98;
  }
  return out;
}

/**
 * Albers equal-area conic for Brazil (standard parallels 2°S and 22°S, origin
 * 12°S 54°W), so areas and shapes stay true at any width. y grows downward.
 */
const albers = (() => {
  const rad = Math.PI / 180;
  const [p1, p2, p0, l0] = [-2 * rad, -22 * rad, -12 * rad, -54 * rad];
  const n = (Math.sin(p1) + Math.sin(p2)) / 2;
  const C = Math.cos(p1) ** 2 + 2 * n * Math.sin(p1);
  const r0 = Math.sqrt(C - 2 * n * Math.sin(p0)) / n;
  return {
    project: ([lon, lat]: number[]) => {
      const r = Math.sqrt(C - 2 * n * Math.sin(lat * rad)) / n;
      const th = n * (lon * rad - l0);
      return [r * Math.sin(th), -(r0 - r * Math.cos(th))];
    },
    unproject: ([x, y]: number[]) => {
      const dy = r0 + y;
      const s = Math.sign(n);
      const r = s * Math.hypot(x, dy);
      const th = Math.atan2(x * s, dy * s);
      return [(l0 + th / n) / rad, Math.asin((C - (r * n) ** 2) / (2 * n)) / rad];
    },
  };
})();

/** Chinese macro-regions (as in section 3), in legend order, with their theme color */
const REGIONS = ['Leste', 'Centro', 'Nordeste', 'Oeste', 'Hong Kong e Macau', 'Sem localização'];
const regionColor = (t: Tokens, region: string) =>
  ({ Leste: t.red, Centro: t.ochre, Nordeste: t.slate, Oeste: t.green, 'Hong Kong e Macau': t.taupe })[region] ??
  mix(t.bg, t.taupe, 0.5);

const works = (n: number) => `${fmt.format(n)} ${n === 1 ? 'trabalho' : 'trabalhos'}`;

async function init(root: HTMLElement) {
  const [geo, mod] = await Promise.all([
    import('../data/brazil-geo.json'),
    import('../data/br-china-institutions.json'),
  ]);
  registerMap('brazil-states', geo.default as Parameters<typeof registerMap>[1]);
  const data = mod.default as unknown as InstitutionData;
  const rows = data.institutions;
  const max = rows[0].n;

  const q = <T extends HTMLElement>(sel: string) => root.querySelector<T>(sel)!;
  const mapEl = q('[data-ex-map]');
  const list = q<HTMLOListElement>('[data-ex-list]');
  const search = q<HTMLInputElement>('[data-ex-search]');
  const count = q('[data-ex-count]');
  const detail = q('[data-ex-detail]');
  const hint = q('[data-ex-hint]');

  const state: { sel?: number; query: string } = { query: '' };
  const keys = rows.map((r) => norm(`${r.name} ${r.city} ${r.uf}`));
  const matches = (i: number) => !state.query || keys[i].includes(state.query);

  // ---- map
  // dot area grows with the works above one: a single work is 5 px, the largest 34 px
  const size = (n: number) => 5 + 29 * Math.sqrt((n - 1) / (max - 1));
  const buildMap = (t: Tokens) => {
    const sel = state.sel;
    const pointStyle = (i: number) =>
      sel === i
        ? { color: t.green, opacity: 1, borderColor: t.text, borderWidth: 1.5 }
        : sel !== undefined || !matches(i)
          ? { color: alpha(t.taupe, 0.35), opacity: 1, borderWidth: 0 }
          : { color: alpha(t.green, 0.7), opacity: 1, borderColor: t.bg, borderWidth: 0.6 };
    // biggest first, so the small ones are drawn on top and stay clickable; the selected one last
    const order = rows.map((_, i) => i).filter((i) => i !== sel);
    if (sel !== undefined) order.push(sel);
    return {
      ...baseOption(t),
      legend: { show: false },
      tooltip: tooltip(t, {
        trigger: 'item',
        formatter: (p: Params) => {
          const r = rows[p.data?.idx];
          return r ? `<b>${r.name}</b><br/>${r.city} (${r.uf})<br/>${works(r.n)} em coautoria com a China` : '';
        },
      }),
      geo: {
        map: 'brazil-states',
        roam: true,
        scaleLimit: { min: 1, max: 40 },
        projection: albers,
        // with a projection the map keeps its proportions inside this box
        top: 8,
        bottom: 8,
        left: 8,
        right: 8,
        itemStyle: { areaColor: mix(t.bg, t.border, 0.45), borderColor: t.bg, borderWidth: 1 },
        emphasis: { disabled: true },
        select: { disabled: true },
        tooltip: { show: false },
      },
      series: [
        {
          type: 'scatter',
          coordinateSystem: 'geo',
          animation: false,
          // the geo's tooltip is off (no box for the states); the points need it back on
          tooltip: { show: true },
          data: order.map((i) => {
            const r = rows[i];
            return {
              idx: i,
              name: r.name,
              value: [r.lon, r.lat, r.n],
              symbolSize: size(r.n),
              itemStyle: pointStyle(i),
              label:
                i === sel
                  ? {
                      show: true,
                      formatter: r.name,
                      // above the point on a phone, where a long name would run off to the right
                      position: mapEl.clientWidth < 600 ? 'top' : 'right',
                      color: t.text,
                      fontFamily: t.font,
                      fontSize: 13,
                      textBorderColor: t.bg,
                      textBorderWidth: 3,
                    }
                  : { show: false },
            };
          }),
          emphasis: { scale: 1.25, itemStyle: { borderColor: t.text, borderWidth: 1.2 } },
        },
      ],
    };
  };
  const map = mountChart(mapEl, buildMap);
  // a click on a dot selects it (or clears it if it was selected); a click anywhere else
  // on the map clears the selection, unless the mouse moved (a pan, not a click)
  let onDot = false;
  let down: [number, number] | undefined;
  map.chart.on('click', (p: Params) => {
    if (p.seriesType !== 'scatter') return;
    onDot = true;
    select(p.data.idx === state.sel ? undefined : p.data.idx);
  });
  const zr = map.chart.getZr();
  zr.on('mousedown', (e: { offsetX: number; offsetY: number }) => {
    down = [e.offsetX, e.offsetY];
  });
  zr.on('click', (e: { offsetX: number; offsetY: number }) => {
    const moved = down && Math.hypot(e.offsetX - down[0], e.offsetY - down[1]) > 4;
    // wait for the dot's own click handler (the two can run in either order), then decide
    setTimeout(() => {
      if (!onDot && !moved && state.sel !== undefined) select(undefined);
      onDot = false;
    });
  });
  // hide the box as soon as the mouse leaves a dot (the states have no tooltip, so it would linger)
  const hideTip = () => map.chart.dispatchAction({ type: 'hideTip' });
  map.chart.on('mouseout', hideTip);
  map.chart.on('globalout', hideTip);

  const zoomBy = (k: number) => {
    const g = (map.chart.getOption().geo as { zoom?: number }[])[0];
    map.chart.setOption({ geo: { zoom: Math.min(40, Math.max(1, (g.zoom ?? 1) * k)) } });
  };
  // the map's own center, to go back to the whole country
  const home = (() => {
    let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const f of (geo.default as { features: { geometry: { coordinates: number[][][][] } }[] }).features)
      for (const poly of f.geometry.coordinates)
        for (const [x, y] of poly[0]) [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
    return albers.project([(x0 + x1) / 2, (y0 + y1) / 2]);
  })();
  root.querySelectorAll<HTMLButtonElement>('[data-ex-zoom]').forEach((b) =>
    b.addEventListener('click', () => {
      const z = b.dataset.exZoom;
      if (z === 'in') zoomBy(1.6);
      else if (z === 'out') zoomBy(1 / 1.6);
      else map.chart.setOption({ geo: { zoom: 1, center: home } });
    }),
  );

  // ---- ranking with search
  const buttons = rows.map((r, i) => {
    const li = document.createElement('li');
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.idx = String(i);
    b.setAttribute('aria-pressed', 'false');
    const nm = document.createElement('span');
    nm.className = 'nm';
    const rk = document.createElement('span');
    rk.className = 'rk';
    rk.textContent = `${i + 1}`;
    nm.append(rk, r.name);
    const uf = document.createElement('span');
    uf.className = 'uf';
    uf.textContent = r.uf;
    nm.append(uf);
    const v = document.createElement('span');
    v.className = 'v';
    v.textContent = fmt.format(r.n);
    const bar = document.createElement('span');
    bar.className = 'bar';
    bar.style.width = `${Math.max(0.5, (100 * r.n) / max)}%`;
    b.append(nm, v, bar);
    b.title = `${r.name} · ${r.city} (${r.uf})`;
    b.addEventListener('click', () => select(i === state.sel ? undefined : i));
    li.append(b);
    list.append(li);
    return b;
  });
  // the ten largest (or the ten largest matches of a search), plus the selected one if it isn't among them
  const TOP = 10;
  const filter = () => {
    const hits = rows.map((_, i) => i).filter(matches);
    const shown = new Set(hits.slice(0, TOP));
    const extra = state.sel !== undefined && !shown.has(state.sel) ? state.sel : undefined;
    buttons.forEach((b, i) => {
      const li = b.parentElement as HTMLElement;
      li.hidden = !shown.has(i) && i !== extra;
      li.classList.toggle('gap', i === extra);
    });
    const total = fmt.format(rows.length);
    count.textContent = !state.query
      ? `As ${TOP} maiores de ${total} instituições; busque para encontrar as demais`
      : hits.length === 0
        ? 'Nenhuma instituição encontrada'
        : hits.length > TOP
          ? `${fmt.format(hits.length)} encontradas; as ${TOP} com mais trabalhos`
          : `${fmt.format(hits.length)} ${hits.length === 1 ? 'encontrada' : 'encontradas'}`;
  };
  search.addEventListener('input', () => {
    state.query = norm(search.value.trim());
    filter();
    map.rerender();
  });
  filter();

  // ---- detail: radar of fields and bubbles of Chinese partners
  let radar: { chart: ChartInstance; rerender: () => void } | undefined;
  let bubbles: { chart: ChartInstance; rerender: () => void } | undefined;

  const buildRadar = (t: Tokens) => {
    const r = rows[state.sel ?? 0];
    const own = r.fields.map((v) => (100 * v) / r.n);
    const all = data.brazil.fields.map((v) => (100 * v) / data.brazil.n);
    const top = Math.min(100, Math.ceil(Math.max(...own, ...all) / 10) * 10);
    const narrow = q('[data-ex-radar]').clientWidth < 440;
    const pct = (v: number) => `${fmt.format(v)}%`;
    return {
      ...baseOption(t),
      legend: { bottom: 0, top: 'auto', data: ['Esta instituição', 'Todos os trabalhos'], textStyle: { color: t.text, fontFamily: t.font, fontSize: 12 } },
      tooltip: tooltip(t, {
        trigger: 'item',
        formatter: (p: Params) =>
          [`<b>${p.name === 'Esta instituição' ? r.name : p.name}</b>`, ...data.fields.map((f, k) => `${f}: ${pct(p.value[k])}`)].join('<br/>'),
      }),
      radar: {
        indicator: data.fields.map((name) => ({ name, max: top })),
        radius: narrow ? '44%' : '62%',
        center: ['50%', '48%'],
        splitNumber: 4,
        axisName: {
          color: t.text,
          fontFamily: t.font,
          fontSize: narrow ? 10 : 12,
          // long names on two lines, so the side labels fit
          formatter: (name?: string) => {
            if (!name || name.length <= 16) return name ?? '';
            const cut = name.includes(' e ') ? name.indexOf(' e ') + 2 : name.lastIndexOf(' ');
            return `${name.slice(0, cut)}\n${name.slice(cut + 1)}`;
          },
        },
        splitLine: { lineStyle: { color: t.grid } },
        splitArea: { show: false },
        axisLine: { lineStyle: { color: t.grid } },
      },
      series: [
        {
          type: 'radar',
          data: [
            {
              name: 'Todos os trabalhos',
              value: all,
              symbol: 'none',
              lineStyle: { color: t.taupe, type: 'dashed', width: 1.2 },
              itemStyle: { color: t.taupe },
            },
            {
              name: 'Esta instituição',
              value: own,
              symbolSize: 4,
              lineStyle: { color: t.red, width: 2 },
              itemStyle: { color: t.red },
              areaStyle: { color: alpha(t.red, 0.22) },
            },
          ],
        },
      ],
    };
  };

  const buildBubbles = (t: Tokens) => {
    const r = rows[state.sel ?? 0];
    const el = q('[data-ex-bubbles]');
    const W = el.clientWidth || 400;
    const H = el.clientHeight || 340;
    const legendH = 30;
    const ps = r.partners.map(([c, n]) => ({ ...data.cn[c], n }));
    const pos = pack(ps.map((p) => Math.sqrt(p.n)), W, H - legendH);
    const present = REGIONS.filter((g) => ps.some((p) => p.region === g));
    return {
      ...baseOption(t),
      animationDurationUpdate: 500,
      legend: { bottom: 0, top: 'auto', data: present, textStyle: { color: t.text, fontFamily: t.font, fontSize: 12 } },
      grid: { left: 0, right: 0, top: 0, bottom: legendH, containLabel: false },
      xAxis: { type: 'value', min: 0, max: W, show: false },
      yAxis: { type: 'value', min: 0, max: H - legendH, show: false, inverse: true },
      tooltip: tooltip(t, {
        trigger: 'item',
        formatter: (p: Params) => {
          const x = ps[p.data.k];
          const where = x.prov ? `${x.prov}${x.region !== x.prov ? ` · ${x.region}` : ''}` : 'Localização não informada';
          return `<b>${x.name}</b><br/><span style="color:${t.muted}">${where}</span><br/>${works(x.n)} com ${r.name}`;
        },
      }),
      series: present.map((g) => ({
        type: 'scatter',
        name: g,
        itemStyle: { color: regionColor(t, g) },
        emphasis: { scale: false, itemStyle: { borderColor: t.text, borderWidth: 1.2 } },
        data: ps.flatMap((p, k) => {
          if (p.region !== g) return [];
          const d = 2 * pos[k].r;
          const fs = d >= 100 ? 12 : 10;
          // a label only where its longest word fits on one line
          const longest = Math.max(...p.name.split(' ').map((w) => w.length));
          const fits = d >= 56 && longest * fs * 0.56 <= d * 0.84;
          const light = g === 'Hong Kong e Macau' || g === 'Sem localização';
          return [
            {
              k,
              value: [pos[k].x, pos[k].y],
              symbolSize: d,
              itemStyle: { color: regionColor(t, g), borderColor: t.bg, borderWidth: 1, opacity: 0.9 },
              label: {
                show: fits,
                formatter: p.name,
                position: 'inside',
                color: light ? t.text : t.surface,
                fontFamily: t.font,
                fontSize: fs,
                lineHeight: fs + 2,
                width: d * 0.84,
                overflow: 'break',
              },
            },
          ];
        }),
      })),
    };
  };

  function select(i: number | undefined) {
    state.sel = i;
    buttons.forEach((b, k) => b.setAttribute('aria-pressed', String(k === i)));
    map.rerender();
    filter();
    detail.hidden = i === undefined;
    hint.hidden = i !== undefined;
    if (i === undefined) return;

    const r = rows[i];
    // zoom in on it, centered (with a projection, ECharts takes the center in projected coordinates)
    const g = (map.chart.getOption().geo as { zoom?: number }[])[0];
    map.chart.setOption({ geo: { center: albers.project([r.lon, r.lat]), zoom: Math.max(g.zoom ?? 1, 6) } });

    q('[data-ex-name]').textContent = r.name;
    const shownPartners = r.partners.length;
    q('[data-ex-meta]').textContent =
      `${r.city} (${r.uf}) · ${works(r.n)} em coautoria com a China` +
      (shownPartners ? ` · ${shownPartners === 1 ? 'parceiro chinês' : `${shownPartners} principais parceiros chineses`}` : '');
    if (!radar) radar = mountChart(q('[data-ex-radar]'), buildRadar, { rebuildOnResize: true });
    else radar.rerender();
    if (!bubbles) bubbles = mountChart(q('[data-ex-bubbles]'), buildBubbles, { rebuildOnResize: true });
    // replace the series: the regions present change from one institution to the next
    else bubbles.chart.setOption(buildBubbles(readTokens()), { replaceMerge: ['series'] });
  }

  q('[data-ex-reset]').addEventListener('click', () => select(undefined));
  root.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && state.sel !== undefined) select(undefined);
  });
}

const observer = new IntersectionObserver(
  (entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      observer.unobserve(e.target);
      init(e.target as HTMLElement).catch((err) => {
        console.error(err);
        (e.target as HTMLElement).dataset.chartError = String(err);
      });
    }
  },
  { threshold: 0.1 },
);
document.fonts.ready.then(() => {
  document.querySelectorAll<HTMLElement>('[data-explorer]').forEach((r) => observer.observe(r));
});
