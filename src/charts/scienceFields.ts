import type { FieldYears } from '../data/brChinaScience';
import { alpha, baseOption, categoryAxis, tooltip, valueAxis } from '../lib/charts';
import { fmt } from '../lib/format';
import type { Builder, Params } from './types';

/**
 * Stacked bars: Brazil–China coauthored works per year, by field. The `scope`
 * control switches between Brazil and works with a Santa Catarina institution.
 * Years after `lastFull` are partial and drawn lighter.
 */
export const scienceFields: Builder<FieldYears> = ({ data, control, root }, t) => {
  const series = control('scope') === 'sc' ? data.fields.sc : data.fields.brasil;
  const colors = [t.red, t.slate, t.ochre, t.green, alpha(t.red, 0.45), alpha(t.slate, 0.45), t.taupe];
  const partial = (i: number) => data.years[i] > data.lastFull;
  const [py, pm] = data.partialThrough.split('-');
  const months = ['jan.', 'fev.', 'mar.', 'abr.', 'maio', 'jun.', 'jul.', 'ago.', 'set.', 'out.', 'nov.', 'dez.'];
  const narrow = root.clientWidth < 640;

  return {
    ...baseOption(t),
    // the legend wraps to three lines on a phone, two on a laptop
    grid: { left: 8, right: 16, top: narrow ? 92 : 64, bottom: 8, containLabel: true },
    tooltip: tooltip(t, {
      trigger: 'axis',
      axisPointer: { type: 'shadow', shadowStyle: { color: alpha(t.taupe, 0.15) } },
      formatter: (ps: Params[]) => {
        const i = ps[0].dataIndex;
        const total = ps.reduce((a: number, p: Params) => a + p.value, 0);
        const head = `<b>${data.years[i]}</b>${partial(i) ? ` (até ${months[Number(pm) - 1]} ${py})` : ''} · ${fmt.format(total)} trabalhos`;
        const rows = [...ps]
          .reverse()
          .filter((p: Params) => p.value > 0)
          .map((p: Params) => `${p.marker}${p.seriesName}: ${fmt.format(p.value)}`);
        return [head, ...rows].join('<br/>');
      },
    }),
    xAxis: categoryAxis(t, {
      data: data.years.map((y, i) => (partial(i) ? `${y}*` : String(y))),
      axisLabel: { color: t.muted, interval: narrow ? 4 : 'auto' },
    }),
    yAxis: valueAxis(t, { axisLabel: { color: t.muted, formatter: (v: number) => fmt.format(v) } }),
    series: series.map((s, k) => ({
      name: s.name,
      type: 'bar',
      stack: 'fields',
      barCategoryGap: '22%',
      data: s.values.map((v, i) => ({ value: v, itemStyle: { opacity: partial(i) ? 0.5 : 1 } })),
      itemStyle: { color: colors[k % colors.length] },
      emphasis: { focus: 'series' },
    })),
  };
};
scienceFields.rebuildOnResize = true;
