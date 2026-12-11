import { i18n } from '../lib/i18n';
import { useTranslation } from 'react-i18next';
import { useEffect, useRef, useState } from 'react';
import {
  AreaSeries,
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  LineSeries,
  createChart,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { CandlestickChart, ChartNoAxesCombined } from 'lucide-react';
import {
  assets,
  intervalSchema,
  type Candle,
  type Interval,
  type Symbol,
} from '@investing-hub/shared/contracts';
import { useCandles } from '../lib/api';
import { fibonacciLevels, movingAverage } from '@investing-hub/shared/analysis';
import { money, turkeyTime, percent } from '../lib/format';
import { Coin, ErrorState, Notice, Skeleton, Status } from './ui';

function chartTimeDate(time: Time) {
  return new Date(
    typeof time === 'number'
      ? time * 1000
      : typeof time === 'string'
        ? Date.parse(`${time}T00:00:00Z`)
        : Date.UTC(time.year, time.month - 1, time.day),
  );
}

function Canvas({
  data,
  mode,
  theme,
  analysis,
}: {
  data: Candle[];
  mode: 'candles' | 'area';
  theme: string;
  analysis: boolean;
}) {
  const { i18n: language } = useTranslation();
  const locale = language.resolvedLanguage ?? 'tr-TR';
  const ref = useRef<HTMLDivElement>(null);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const update = useRef<((candles: Candle[]) => void) | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const dark = theme === 'dark';
    const chart = createChart(ref.current, {
      autoSize: true,
      height: 310,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: dark ? '#8a9aa9' : '#607286',
        fontFamily: 'Inter, system-ui, sans-serif',
        fontSize: 11,
        attributionLogo: true,
      },
      grid: {
        vertLines: { visible: false },
        horzLines: { color: dark ? '#ffffff08' : '#162b4010' },
      },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.12, bottom: 0.23 } },
      timeScale: {
        borderVisible: false,
        timeVisible: true,
        shiftVisibleRangeOnNewBar: false,
        tickMarkFormatter: (time: Time) =>
          new Intl.DateTimeFormat(locale, {
            timeZone: 'Europe/Istanbul',
            day: '2-digit',
            month: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
          }).format(chartTimeDate(time)),
      },
      localization: {
        locale,
        priceFormatter: (price: number) => money(price),
        timeFormatter: (time: Time) =>
          new Intl.DateTimeFormat(locale, {
            timeZone: 'Europe/Istanbul',
            dateStyle: 'short',
            timeStyle: 'short',
          }).format(chartTimeDate(time)),
      },
    });
    const time = (c: Candle) => Math.floor(c.openTime / 1000) as UTCTimestamp;
    const series =
      mode === 'candles'
        ? chart.addSeries(CandlestickSeries, {
            upColor: '#31c9a1',
            downColor: '#ed7288',
            borderVisible: false,
            wickUpColor: '#31c9a1',
            wickDownColor: '#ed7288',
          })
        : chart.addSeries(AreaSeries, {
            lineColor: '#31c9a1',
            topColor: '#31c9a130',
            bottomColor: '#31c9a100',
            lineWidth: 2,
          });
    const average = analysis
      ? chart.addSeries(LineSeries, {
          color: '#dbaf6d',
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
        })
      : null;
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: 'volume',
      priceFormat: { type: 'volume' },
      priceLineVisible: false,
      lastValueVisible: false,
    });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    let previous: Candle[] = [];
    let levels: ReturnType<typeof series.createPriceLine>[] = [];
    update.current = (candles) => {
      const scale = chart.timeScale();
      const range = scale.getVisibleLogicalRange();
      const following = range !== null && range.to >= previous.length - 1;
      // Binance's fixed 180-bar window drops old bars as a new minute arrives.
      // Anchor a panned view to the surviving timestamps, not the old array indices.
      const removed = previous.findIndex((c) => c.openTime === candles[0]?.openTime);
      const prepended = candles.findIndex((c) => c.openTime === previous[0]?.openTime);
      const offset = following
        ? candles.length - previous.length
        : removed >= 0
          ? -removed
          : Math.max(0, prepended);
      if (mode === 'candles')
        series.setData(
          candles.map((c) => ({
            time: time(c),
            open: c.open,
            high: c.high,
            low: c.low,
            close: c.close,
          })),
        );
      else series.setData(candles.map((c) => ({ time: time(c), value: c.close })));
      volume.setData(
        candles.map((c) => ({
          time: time(c),
          value: c.volume,
          color: c.close >= c.open ? '#31c9a130' : '#ed728830',
        })),
      );
      average?.setData(
        movingAverage(candles).map((p) => ({
          time: Math.floor(p.openTime / 1000) as UTCTimestamp,
          value: p.value,
        })),
      );
      levels.forEach((level) => series.removePriceLine(level));
      levels = analysis
        ? fibonacciLevels(candles).map((level) =>
            series.createPriceLine({
              price: level.price,
              color: '#8293a677',
              lineWidth: 1,
              lineStyle: 2,
              axisLabelVisible: false,
              title: percent(level.ratio * 100),
            }),
          )
        : [];
      if (range && previous.length) {
        const shifted = { from: range.from + offset, to: range.to + offset };
        // If the entire viewed history expired, keep the zoom at the oldest data.
        if (shifted.to < 0) {
          shifted.from = 0;
          shifted.to = range.to - range.from;
        }
        scale.setVisibleLogicalRange(shifted);
      } else if (candles.length) scale.fitContent();
      previous = candles;
    };
    chart.subscribeCrosshairMove((p) => {
      setHoverTime(typeof p.time === 'number' ? p.time * 1000 : null);
    });
    return () => {
      update.current = null;
      chart.remove();
    };
  }, [mode, theme, analysis, locale]);
  useEffect(() => {
    update.current?.(data);
  }, [data, mode, theme, analysis, locale]);
  const candle = data.find((c) => c.openTime === hoverTime) ?? data.at(-1);
  return (
    <>
      <div className="ohlc" aria-live="off">
        {candle && (
          <>
            <span>{turkeyTime(candle.openTime)}</span>
            <span>
              {i18n.t('priceChart.o')}
              <b>{money(candle.open)}</b>
            </span>
            <span>
              {i18n.t('priceChart.h')}
              <b>{money(candle.high)}</b>
            </span>
            <span>
              {i18n.t('priceChart.l')}
              <b>{money(candle.low)}</b>
            </span>
            <span>
              {i18n.t('priceChart.c')}
              <b>{money(candle.close)}</b>
            </span>
            <span>
              {candle.completed ? i18n.t('priceChart.closed') : i18n.t('priceChart.inProgress')}
            </span>
          </>
        )}
      </div>
      <div
        ref={ref}
        className="price-canvas"
        role="img"
        aria-label={i18n.t('priceChart.interactivePriceAndVolumeChartDragTo')}
      />
    </>
  );
}
export function PriceChart({
  symbol,
  onSymbol,
  theme,
}: {
  symbol: Symbol;
  onSymbol: (symbol: Symbol) => void;
  theme: string;
}) {
  useTranslation();
  const [interval, setInterval] = useState<Interval>('1d');
  const [mode, setMode] = useState<'candles' | 'area'>('candles');
  const [showData, setShowData] = useState(false);
  const [analysis, setAnalysis] = useState(false);
  const query = useCandles(symbol, interval);
  const asset = assets.find((a) => a.symbol === symbol)!;
  const close = query.data?.data.at(-1)?.close;
  return (
    <section className="panel chart-panel" aria-label={i18n.t('priceChart.assetChart')}>
      <div className="panel-heading">
        <div className="asset-heading">
          <Coin symbol={symbol} />
          <div>
            <div className="eyebrow">{i18n.t('priceChart.marketExplorer')}</div>
            <label className="asset-select">
              <span className="sr-only">{i18n.t('priceChart.chartAsset')}</span>
              <select value={symbol} onChange={(e) => onSymbol(e.target.value as Symbol)}>
                {assets.map((a) => (
                  <option key={a.symbol} value={a.symbol}>
                    {a.name} {i18n.t('priceChart.usdt')}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        <div className="chart-price">
          {money(close)} <small>USDT</small>
          <span>
            {asset.base} {i18n.t('priceChart.spotMarket')}
          </span>
        </div>
      </div>
      <div className="chart-toolbar">
        <div className="segmented" aria-label={i18n.t('priceChart.candleInterval')}>
          {intervalSchema.options.map((i) => (
            <button
              key={i}
              title={i === '1m' ? i18n.t('priceChart.oneMinuteInterval') : undefined}
              aria-pressed={interval === i}
              className={interval === i ? 'selected' : ''}
              onClick={() => setInterval(i)}
            >
              {i18n.t('common:chart.interval.' + i)}
            </button>
          ))}
        </div>
        <div className="segmented">
          <button
            aria-label={i18n.t('priceChart.candlestickChart')}
            aria-pressed={mode === 'candles'}
            className={mode === 'candles' ? 'selected' : ''}
            onClick={() => setMode('candles')}
          >
            <CandlestickChart size={17} />
          </button>
          <button
            aria-label={i18n.t('priceChart.areaChart')}
            aria-pressed={mode === 'area'}
            className={mode === 'area' ? 'selected' : ''}
            onClick={() => setMode('area')}
          >
            <ChartNoAxesCombined size={17} />
          </button>
        </div>
      </div>
      <div className="analysis-toolbar">
        <button
          className="text-button"
          aria-pressed={analysis}
          onClick={() => setAnalysis(!analysis)}
        >
          {analysis ? i18n.t('priceChart.hide') : i18n.t('priceChart.show')}{' '}
          {i18n.t('priceChart.sma20FibonacciLevels')}
        </button>
        <span>{i18n.t('priceChart.closedCandlesDescriptiveIndicators')}</span>
      </div>
      {query.isPending ? (
        <Skeleton rows={5} />
      ) : query.data ? (
        <>
          <Canvas
            key={`${symbol}-${interval}`}
            data={query.data.data}
            mode={mode}
            theme={theme}
            analysis={analysis}
          />
          {query.data.meta.stale || query.isError ? (
            <Notice>{i18n.t('priceChart.showingLastAvailableCandlesPricesMayBe')}</Notice>
          ) : null}
        </>
      ) : (
        <ErrorState
          message={i18n.t('priceChart.weCouldnTRetrieveCandlesFromThe')}
          retry={() => void query.refetch()}
        />
      )}
      <div className="chart-footer">
        <Status meta={query.data?.meta} failed={query.isError} />
        <button
          className="text-button"
          onClick={() => setShowData(!showData)}
          aria-expanded={showData}
        >
          {i18n.t(showData ? 'priceChart.hideData' : 'priceChart.viewData')}
        </button>
      </div>
      {showData && query.data && (
        <div className="table-scroll">
          <table>
            <caption className="sr-only">
              {i18n.t('priceChart.lastTenCandlesUtcPricesInUsdt')}
            </caption>
            <thead>
              <tr>
                <th>{i18n.t('priceChart.utcOpen')}</th>
                <th>{i18n.t('common:chart.open')}</th>
                <th>{i18n.t('common:chart.high')}</th>
                <th>{i18n.t('common:chart.low')}</th>
                <th>{i18n.t('priceChart.close')}</th>
                <th>{i18n.t('priceChart.baseVolume')}</th>
                <th>{i18n.t('priceChart.status')}</th>
              </tr>
            </thead>
            <tbody>
              {query.data.data.slice(-10).map((c) => (
                <tr key={c.openTime}>
                  <td>{turkeyTime(c.openTime)}</td>
                  <td>{money(c.open)}</td>
                  <td>{money(c.high)}</td>
                  <td>{money(c.low)}</td>
                  <td>{money(c.close)}</td>
                  <td>{money(c.volume)}</td>
                  <td>
                    {c.completed ? i18n.t('priceChart.closed') : i18n.t('priceChart.inProgress')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
