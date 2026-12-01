/**
 * Coautoria científica Brasil–China (OpenAlex), gerada por analysis/br_china_science.py.
 * Não edite br-china-science.json à mão: rode o script de novo.
 */
import raw from './br-china-science.json';
import type { Series } from './scChina';

export interface FieldYears {
  years: number[];
  /** last complete year; later years are partial */
  lastFull: number;
  /** "AAAA-MM": how far the partial year goes */
  partialThrough: string;
  /** works per year by field, for Brazil as a whole and for works with a Santa Catarina institution */
  fields: { brasil: Series[]; sc: Series[] };
}

interface Named {
  name: string;
  value: number;
}

export interface BrChinaScience extends FieldYears {
  kpis: {
    total: number;
    lastYear: number;
    growth10y: number;
    consortia: number;
    top10: number;
    scTotal: number;
    scShare: number;
    scLastYear: number;
    topFieldShare: { name: string; share: number };
    topPair: { br: string; cn: string; works: number };
    scInstitutions: Named[];
    scPartners: Named[];
    topProvinces: string[];
    institutionsBr: number;
    fixedLocations: number;
  };
}

export const brChinaScience = raw as BrChinaScience;

/** src/data/br-china-institutions.json: loaded on demand by the institution map */
export interface InstitutionData {
  /** radar axes (fields), in the order of every `fields` list */
  fields: string[];
  /** all Brazil–China works: total and per field */
  brazil: { n: number; fields: number[] };
  /** Chinese partner institutions, referenced by index in `partners` */
  cn: { name: string; prov: string | null; region: string }[];
  /** Brazilian institutions, most works first */
  institutions: {
    name: string;
    city: string;
    uf: string;
    lon: number;
    lat: number;
    /** coauthored works */
    n: number;
    fields: number[];
    /** [index in `cn`, works together], most first */
    partners: [number, number][];
  }[];
}
