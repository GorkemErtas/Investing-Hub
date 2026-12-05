import { ApiError } from '@investing-hub/shared/client';
import { apiOrigin, portfolioDemo } from './apiOrigin';
import { portfolioSnapshotsSchema, type PortfolioSnapshots } from '@investing-hub/shared/snapshots';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { forecastSchema, type ForecastHorizon } from '@investing-hub/shared/forecasts';
import { objectiveForecastSchema } from '@investing-hub/shared/objectives';
import {
  candlesResponseSchema,
  marketsResponseSchema,
  predictionSchema,
  type Interval,
  type Symbol,
} from '@investing-hub/shared/contracts';

async function get<T>(path: string, schema: z.ZodType<T>, signal: AbortSignal): Promise<T> {
  const response = await fetch(`${apiOrigin}/api${path}`, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code = z.object({ error: z.object({ code: z.string() }) }).safeParse(body);
    throw new ApiError(
      response.status,
      code.success
        ? code.data.error.code
        : response.status === 429
          ? 'RATE_LIMITED'
          : 'SERVICE_ERROR',
      'Request failed',
    );
  }
  const result = schema.safeParse(await response.json());
  if (!result.success) throw new ApiError(502, 'INVALID_RESPONSE', 'Invalid response');
  return result.data;
}
export const useMarkets = () =>
  useQuery({
    queryKey: ['markets'],
    queryFn: ({ signal }) => get('/markets', marketsResponseSchema, signal),
    staleTime: 30000,
    refetchInterval: 60000,
    retry: 1,
  });
export const useCandles = (symbol: Symbol, interval: Interval) =>
  useQuery({
    queryKey: ['candles', symbol, interval],
    queryFn: ({ signal }) =>
      get(`/candles/${symbol}?interval=${interval}`, candlesResponseSchema, signal),
    staleTime: 30000,
    refetchInterval: 60000,
    retry: 1,
  });
function useSnapshotSelection<T>(select: (value: PortfolioSnapshots) => T) {
  return useQuery({
    queryKey: ['portfolio-snapshots'],
    queryFn: ({ signal }) => get('/demo/snapshots', portfolioSnapshotsSchema, signal),
    select,
    enabled: portfolioDemo,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}
export const usePrediction = (symbol: Symbol) => {
  const snapshot = useSnapshotSelection((value) =>
    value.recordedDaily.forecasts.find((row) => row.symbol === symbol),
  );
  const live = useQuery({
    enabled: !portfolioDemo,
    queryKey: ['prediction', symbol],
    queryFn: ({ signal }) => get(`/predictions/${symbol}`, predictionSchema, signal),
    staleTime: 300000,
    retry: 1,
  });
  return portfolioDemo ? snapshot : live;
};
export const useForecast = (symbol: Symbol, horizon: ForecastHorizon) => {
  const snapshot = useSnapshotSelection((value) =>
    value.recordedMinute.forecasts.find((row) => row.symbol === symbol && row.horizon === horizon),
  );
  const live = useQuery({
    enabled: !portfolioDemo,
    queryKey: ['forecast-v2', symbol, horizon],
    queryFn: ({ signal }) =>
      get(`/v2/forecasts/${symbol}?horizon=${horizon}`, forecastSchema, signal),
    staleTime: 10000,
    refetchInterval: 15000,
    retry: 1,
  });
  return portfolioDemo ? snapshot : live;
};
export const useObjectiveForecast = (symbol: Symbol, horizon: ForecastHorizon) => {
  const snapshot = useSnapshotSelection((value) =>
    value.recordedObjectives.forecasts.find(
      (row) => row.symbol === symbol && row.horizon === horizon,
    ),
  );
  const live = useQuery({
    enabled: !portfolioDemo,
    queryKey: ['forecast-objectives-v3', symbol, horizon],
    queryFn: ({ signal }) =>
      get(`/v3/forecasts/${symbol}?horizon=${horizon}`, objectiveForecastSchema, signal),
    staleTime: 10000,
    refetchInterval: 15000,
    retry: 1,
  });
  return portfolioDemo ? snapshot : live;
};
