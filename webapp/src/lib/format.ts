import { i18n } from './i18n';
import { localeValue, formatDate, formatNumber } from '@investing-hub/shared/localization';
export const number = (value: number | null | undefined, options: Intl.NumberFormatOptions = {}) =>
  formatNumber(value, localeValue(i18n.resolvedLanguage), options);
const TURKEY_TIME_ZONE = 'Europe/Istanbul';
export const date = (value: string | number | Date) =>
  new Intl.DateTimeFormat(localeValue(i18n.resolvedLanguage), {
    timeZone: TURKEY_TIME_ZONE,
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  }).format(new Date(value));
export const money = (value: number | null | undefined, compact = false) =>
  value == null
    ? '—'
    : new Intl.NumberFormat(localeValue(i18n.resolvedLanguage), {
        maximumFractionDigits: value !== 0 && Math.abs(value) < 1 ? 6 : 2,
        minimumFractionDigits: compact ? 0 : 2,
        notation: compact ? 'compact' : 'standard',
      }).format(value);
export const percent = (value: number) =>
  number(value / 100, {
    style: 'percent',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: value > 0 ? 'always' : 'auto',
  });
export const turkeyTime = (value: string | number) =>
  `${new Intl.DateTimeFormat(localeValue(i18n.resolvedLanguage), {
    timeZone: TURKEY_TIME_ZONE,
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))} TRT`;
