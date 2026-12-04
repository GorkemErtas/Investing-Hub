"""Reproducible planning estimate, not measured AWS usage; USD, 30 days."""
import json

RATES = {'lambdaRequest': .0000002, 'lambdaGbSecond': .0000166667,
         'httpApiRequest': .00000106, 's3Get': .0000004, 's3Put': .000005,
         's3GbMonth': .023, 'schedulerInvocation': .000001,
         'logIngestGb': .54, 'logStorageGbMonth': .028,
         'fargateCpuHour': .0445, 'fargateGbHour': .0049,
         'ipv4Hour': .005, 'egressGb': .09, 'ecrGbMonth': .10}


def estimate(visitors, *, shared_allowances=False, hobby=False, inference_seconds=5):
    calls, minute, daily = visitors*30, 30*24*60, 30
    compute = calls*.5*.25 + minute*2*inference_seconds
    requests = calls+minute
    logs = (calls*1024 + minute*16*1024 + daily*64*1024)/1e9
    egress = calls*20*1024/1e9
    gets = calls*2 + minute*2 + minute*.01*75 + daily*79
    puts = calls + minute*4 + daily*4
    daily_hours = daily*26/60  # 25-minute deadline plus a minute of startup budget
    if shared_allowances:
        compute, requests = max(0, compute-400000), max(0, requests-1000000)
    line = {
        'Vercel': 0 if hobby else 20,
        'Lambda requests': requests*RATES['lambdaRequest'],
        'Lambda compute': compute*RATES['lambdaGbSecond'],
        'HTTP API': calls*RATES['httpApiRequest'],
        'S3 requests': gets*RATES['s3Get'] + puts*RATES['s3Put'],
        'S3 storage (5 GB average)': 5*RATES['s3GbMonth'],
        'Scheduler': 0 if shared_allowances else (minute+daily)*RATES['schedulerInvocation'],
        'CloudWatch ingest + 14-day storage':
            (max(0, logs-5) if shared_allowances else logs)*(RATES['logIngestGb']+RATES['logStorageGbMonth']*14/30),
        'Fargate daily': daily_hours*(RATES['fargateCpuHour']+2*RATES['fargateGbHour']),
        'Fargate public IPv4': daily_hours*RATES['ipv4Hour'],
        'API internet data transfer': (max(0, egress-100) if shared_allowances else egress)*RATES['egressGb'],
        'ECR (1 GB images)': RATES['ecrGbMonth'],
    }
    return {'visitors': visitors, 'apiCalls': calls, 'apiEgressGb': egress,
            'frontendGb': visitors*1024*1024/1e9, 'lines': line, 'total': sum(line.values())}


if __name__ == '__main__':
    print(json.dumps({
        'grossPro': [estimate(v) for v in (1000, 10000, 100000)],
        'eligibleAllowances': [estimate(v, shared_allowances=True, hobby=v < 100000) for v in (1000, 10000, 100000)],
        'minuteComputeSensitivity': {str(s): estimate(1000, inference_seconds=s)['lines']['Lambda compute'] for s in (1, 5, 15, 30)},
    }, indent=2))
