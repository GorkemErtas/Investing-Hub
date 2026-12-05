"""Measured-container-based projections, never actual AWS billed usage. USD/30 days."""
import argparse
import json
from pathlib import Path
import statistics

RATES = {'lambdaRequest': .0000002, 'lambdaGbSecond': .0000166667,
         'httpApiRequest': .00000106, 's3Get': .0000004, 's3Put': .000005,
         's3GbMonth': .023, 'schedulerInvocation': .000001,
         'logIngestGb': .54, 'logStorageGbMonth': .028,
         'fargateCpuHour': .0445, 'fargateGbHour': .0049,
         'ipv4Hour': .005, 'egressGb': .09, 'ecrGbMonth': .10,
         'cdnEgressGb': .085, 'cdnHttpsRequest': .012/10000,
         'cdnFunction': .10/1000000}


def duration_seconds(cold_ms, warm_ms, cold_fraction=.01):
    if not 0 <= cold_fraction <= 1 or min(cold_ms, warm_ms) < 0:
        raise ValueError('invalid_duration_assumptions')
    return (cold_ms*cold_fraction + warm_ms*(1-cold_fraction))/1000


def estimate(visitors, *, architecture='C', shared_allowances=False,
             inference_seconds, memory_mb=2048, daily_minutes=2):
    if architecture not in ('A', 'B', 'C', 'D') or visitors < 0:
        raise ValueError('invalid_cost_scenario')
    frontend_gb, cdn_requests = visitors*1024*1024/1e9, visitors*10
    eligible = architecture != 'A' or (frontend_gb <= 100 and cdn_requests <= 1000000)
    if architecture == 'D':
        return {'architecture': 'D', 'visitors': visitors, 'total': 15.,
                'lines': {'Observed EC2 aggregate reference': 15.},
                'capacityAtTrafficUnverified': True}
    calls, minute, daily = visitors*30, 30*24*60, 30
    compute = calls*.5*.25 + minute*memory_mb/1024*inference_seconds
    requests = calls+minute
    logs = (calls*1024 + minute*16*1024 + daily*64*1024)/1e9
    egress = calls*20*1024/1e9
    gets = calls*2 + minute*2 + minute*.01*75 + daily*78
    puts = calls + minute*4 + daily*4
    daily_hours = daily*max(1, daily_minutes)/60
    if shared_allowances:
        compute, requests = max(0, compute-400000), max(0, requests-1000000)
    line = {
        'Frontend hosting fee': 20 if architecture == 'B' else 0,
        'Lambda requests': requests*RATES['lambdaRequest'],
        'Lambda compute': compute*RATES['lambdaGbSecond'],
        'HTTP API': calls*RATES['httpApiRequest'],
        'S3 requests': gets*RATES['s3Get'] + puts*RATES['s3Put'],
        'S3 storage (5 GB average)': 5*RATES['s3GbMonth'],
        'Scheduler': max(0, minute+daily-(14000000 if shared_allowances else 0))*RATES['schedulerInvocation'],
        'CloudWatch ingest + 14-day storage':
            (max(0, logs-5) if shared_allowances else logs)*(RATES['logIngestGb']+RATES['logStorageGbMonth']*14/30),
        'Fargate daily': daily_hours*(RATES['fargateCpuHour']+2*RATES['fargateGbHour']),
        'Fargate public IPv4': daily_hours*RATES['ipv4Hour'],
        'API internet data transfer': (max(0, egress-100) if shared_allowances else egress)*RATES['egressGb'],
        'ECR (1 GB images)': RATES['ecrGbMonth'],
    }
    if architecture == 'C':
        # Private S3 origin, pay-as-you-go CloudFront, one SPA rewrite function.
        # Allowances are ACCOUNT totals, not a per-distribution grant.
        line.update({
            'CloudFront internet transfer': max(0, frontend_gb-(1000 if shared_allowances else 0))*RATES['cdnEgressGb'],
            'CloudFront HTTPS requests': max(0, cdn_requests-(10000000 if shared_allowances else 0))*RATES['cdnHttpsRequest'],
            'CloudFront SPA rewrite': max(0, cdn_requests-(2000000 if shared_allowances else 0))*RATES['cdnFunction'],
            'Frontend S3 origin': .05*RATES['s3GbMonth']+100*RATES['s3Put']+cdn_requests*.05*RATES['s3Get'],
        })
    return {'architecture': architecture, 'visitors': visitors, 'apiCalls': calls, 'apiEgressGb': egress,
            'frontendGb': frontend_gb, 'hobbyFitsModeledQuota': eligible,
            'inferenceSeconds': inference_seconds, 'memoryMb': memory_mb,
            'lines': line, 'total': sum(line.values()),
            'usableTotal': sum(line.values()) if eligible else None}


def projections(evidence):
    memory = []
    for profile in evidence['frozen']['profiles']:
        size = profile['memoryMb']
        live = evidence['liveMinute'][str(size)]
        cold = live['runs'][0]['initializationAndHandlerMs']
        warm = statistics.mean(r['handlerMs'] for r in live['runs'][1:])
        seconds = duration_seconds(cold, warm)
        offline = duration_seconds(profile['coldMs']['mean'], profile['warmMs']['mean'])
        memory.append({'memoryMb': size, 'measuredLiveColdMs': cold,
            'measuredLiveWarmMeanMs': warm, 'assumedColdFraction': .01,
            'projectedLiveSeconds': seconds,
            'offlineComputeOnlyMonthly': 43200*size/1024*offline*RATES['lambdaGbSecond'],
            'liveNetworkMonthlyCompute': 43200*size/1024*seconds*RATES['lambdaGbSecond']})
    selected = next(p for p in memory if p['memoryMb'] == 2048)
    seconds = selected['projectedLiveSeconds']
    return {'scope': 'Container-observation projections; AWS billed duration, init, S3 latency and cold frequency unmeasured',
        'memoryComparison': memory,
        'gross': {a: [estimate(v, architecture=a, inference_seconds=seconds) for v in (1000, 10000, 100000)] for a in 'ABCD'},
        'conditionalUnusedAllowances': {a: [estimate(v, architecture=a, inference_seconds=seconds,
            shared_allowances=True) for v in (1000, 10000, 100000)] for a in 'ABCD'},
        'monthlyMinuteComputeSensitivity': {str(s): 43200*2*s*RATES['lambdaGbSecond'] for s in (5, 10, 15, 30, 80)},
        'dailyMonthlyComputeAndIp': {str(m): 30*m/60*(RATES['fargateCpuHour']+2*RATES['fargateGbHour']+RATES['ipv4Hour']) for m in (1, 2, 26)}}


def portfolio_estimate(visitors, *, cloud_refreshes=0, optional_inference=False,
                       backend_allowances=False, storage_credit=False, daily_schedule=False):
    """Free-plan frontend, separately metered API/S3; manual snapshots by default.

    API 250ms/512MiB and cloud refresh 20s/1024MiB are budgets, not AWS metrics.
    The 20s budget exceeds the observed 13.585s local cold inference, allowing
    unmeasured model transfer/platform overhead. Infrequent calls assume ALL cold.
    """
    if visitors < 0 or cloud_refreshes < 0 or (cloud_refreshes and not optional_inference):
        raise ValueError('invalid_portfolio_scenario')
    calls = visitors*30
    compute = calls*.5*.25 + cloud_refreshes*20
    requests = calls+cloud_refreshes
    # One archive read per visitor (two heads, three blobs); live quote/chart
    # calls do not read forecasts. Budget a 100% static origin miss rate.
    gets = calls + visitors*5 + visitors*10 + cloud_refreshes*77
    puts = calls + 200 + 8 + cloud_refreshes*4
    # Conservative initialization budget: a LIST probe for every API counter
    # read, both manual publication heads and each optional refresh head.
    # Existing readable keys need no probe. LIST uses the PUT/LIST request rate.
    probes = calls + 2 + cloud_refreshes
    logs = (calls*1024+50*1024+cloud_refreshes*16*1024)/1e9
    transfer = calls*20*1024/1e9
    if backend_allowances:
        compute, requests = max(0, compute-400000), max(0, requests-1000000)
    lines = {
        'CloudFront FREE + associated WAF + edge functions': 0.,
        'ACM non-exportable public certificate': 0.,
        'S3 Standard storage (0.25 GB budget)': 0. if storage_credit else .25*RATES['s3GbMonth'],
        'S3 requests (API limiting, snapshots, frontend)': gets*RATES['s3Get']+puts*RATES['s3Put'],
        'S3 missing-key probes (LIST budget)': probes*RATES['s3Put'],
        'Lambda requests': requests*RATES['lambdaRequest'],
        'Lambda compute': compute*RATES['lambdaGbSecond'],
        'HTTP API': calls*RATES['httpApiRequest'],
        'CloudWatch ingest + 7-day storage': max(0, logs-(5 if backend_allowances else 0))*(RATES['logIngestGb']+RATES['logStorageGbMonth']*7/30),
        'Direct API internet transfer': max(0, transfer-(100 if backend_allowances else 0))*RATES['egressGb'],
        'Scheduler (hypothetical daily refresh only)': (cloud_refreshes*RATES['schedulerInvocation'] if daily_schedule and not backend_allowances else 0),
        'Optional retained ECR images (1 GB budget)': RATES['ecrGbMonth'] if optional_inference else 0,
    }
    return {'visitors': visitors, 'apiCalls': calls, 'frontendGb': visitors*1024*1024/1e9,
        'frontendRequests': visitors*10, 'cloudRefreshes': cloud_refreshes,
        'assumedApiMs': 250, 'assumedRefreshMs': 20000, 'lines': lines, 'total': sum(lines.values()),
        'freePlanEligibilityAndActivationRequired': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, default=Path('docs/serverless/measurements-2026-12-04.json'))
    parser.add_argument('--legacy', action='store_true', help='Reproduce the superseded continuous-worker comparison')
    args = parser.parse_args()
    output = projections(json.loads(args.evidence.read_text())) if args.legacy else {
        'scope': 'AWS portfolio projections, Free subscription ACTIVE; no backend allowances/credits in paidBackend',
        'paidBackend': [portfolio_estimate(v) for v in (10, 100, 1000)],
        'conditionalUnusedAllowances': [portfolio_estimate(v, backend_allowances=True, storage_credit=True) for v in (10, 100, 1000)],
        'fourOperatorCloudRefreshes': [portfolio_estimate(v, optional_inference=True, cloud_refreshes=4) for v in (10, 100, 1000)],
        'hypotheticalDailyRefresh': [portfolio_estimate(v, optional_inference=True, cloud_refreshes=30, daily_schedule=True) for v in (10, 100, 1000)],
    }
    print(json.dumps(output, indent=2))
