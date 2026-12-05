"""Read-only AWS preflight. Never creates resources or prints credential values.

Writes only a sanitized report under ignored .serverless/. IAM simulation is an
indication, not proof of effective SCP/session/resource policies or eligibility.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = {
    'sts': {'get_caller_identity'}, 'freetier': {'get_account_plan_state'},
    'pricing-plan-manager': {'list_subscriptions'},
    'wafv2': {'check_capacity'}, 'acm': {'list_certificates'},
    'cloudformation': {'get_template_summary', 'validate_template', 'describe_type'},
    'lambda': {'get_account_settings'}, 'iam': {'get_role', 'simulate_principal_policy'},
    'service-quotas': {'get_service_quota'},
}


def read(session, service, method, region, **kwargs):
    if method not in ALLOWED.get(service, set()):
        raise ValueError('mutating_or_unreviewed_api_forbidden')
    from botocore.config import Config
    return getattr(session.client(service, region_name=region,
        config=Config(connect_timeout=3, read_timeout=10, retries={'max_attempts': 1})), method)(**kwargs)


def all_pages(session, service, method, region, collection, token_key, **kwargs):
    items, seen = [], set()
    for _ in range(100):
        response = read(session, service, method, region, **kwargs)
        items.extend(response.get(collection, []))
        token = response.get(token_key)
        if not token: return items
        if token in seen: raise ValueError('repeated_pagination_token')
        seen.add(token); kwargs[token_key] = token
    raise ValueError('pagination_bound_exceeded')


def collect(session):
    report = {'checkedAt': datetime.now(timezone.utc).isoformat(),
        'configuredRegion': session.region_name,
        'targetRegions': {'api': 'eu-north-1', 'frontendAndPlansAndAcm': 'us-east-1'},
        'deploymentReady': False, 'checks': {},
        'limits': ['No resources created; no regional connectivity probe.',
                   'No deployed application roles/buckets validated.',
                   'Simulation does not establish effective deployment permissions.']}
    checks = report['checks']
    try:
        credentials = session.get_credentials()
    except Exception as error:
        checks['credentials'] = {'status': 'blocked', 'errorType': type(error).__name__}
        return report
    if credentials is None:
        checks['credentials'] = {'status': 'blocked', 'reason': 'no_local_aws_credentials'}
        return report
    checks['credentials'] = {'status': 'available', 'provider': credentials.method}

    def attempt(label, operation):
        try:
            value = operation()
            checks[label] = {'status': 'read_succeeded', 'result': value}
            return value
        except Exception as error:
            # Do not stringify exceptions: credential-process/HTTP errors can
            # embed credentials, URLs, session identities or other private data.
            checks[label] = {'status': 'unverified', 'errorType': type(error).__name__}
            return None

    try:
        identity = read(session, 'sts', 'get_caller_identity', 'eu-north-1')
    except Exception as error:
        checks['identity'] = {'status': 'blocked', 'errorType': type(error).__name__}
        return report
    account, arn = identity['Account'], identity['Arn']
    checks['identity'] = {'status': 'verified', 'accountMasked': '*'*8+account[-4:],
                          'principalType': arn.split(':', 5)[-1].split('/')[0]}
    def plan():
        result = read(session, 'freetier', 'get_account_plan_state', 'us-east-1')
        return {key: result.get(key) for key in ('accountPlanType', 'accountPlanStatus')}
    attempt('accountPlan', plan)
    def subscriptions():
        rows = all_pages(session, 'pricing-plan-manager', 'list_subscriptions', 'us-east-1',
                         'subscriptionSummaries', 'nextToken')
        free = [row for row in rows if row.get('planFamily') == 'CloudFront' and row.get('planTier') == 'FREE']
        return {'totalSubscriptions': len(rows), 'freeSubscriptions': len(free),
            'freeStatuses': [row.get('status') for row in free],
            'note': 'Counts do not prove eligibility or future activation; no subscription created.'}
    attempt('subscriptions', subscriptions)
    from deploy.serverless.check_security import CloudFormationLoader
    import yaml
    frontend = yaml.load((ROOT/'deploy/serverless/frontend.yaml').read_text(), Loader=CloudFormationLoader)
    attempt('wafRuleCapacity', lambda: {'wcu': read(session, 'wafv2', 'check_capacity', 'us-east-1',
        Scope='CLOUDFRONT', Rules=frontend['Resources']['WebAcl']['Properties']['Rules'])['Capacity']})
    def certificates():
        rows = all_pages(session, 'acm', 'list_certificates', 'us-east-1',
            'CertificateSummaryList', 'NextToken', CertificateStatuses=['ISSUED', 'PENDING_VALIDATION'],
            Includes={'keyTypes': ['RSA_2048', 'RSA_3072', 'RSA_4096', 'EC_prime256v1', 'EC_secp384r1', 'EC_secp521r1']})
        names = {'investinghub.gorkemertas.com', '*.gorkemertas.com'}
        matches = [r for r in rows if names.intersection([r.get('DomainName'), *r.get('SubjectAlternativeNameSummaries', [])])]
        return {'matchingSummaryStatuses': [r.get('Status') for r in matches],
                'note': 'Describe the chosen certificate privately before custom-domain use; no ARN or validation token logged.'}
    attempt('acmSummaries', certificates)
    attempt('lambdaLimits', lambda: {k: v for k, v in read(session, 'lambda', 'get_account_settings',
        'eu-north-1')['AccountLimit'].items() if k in ('ConcurrentExecutions', 'UnreservedConcurrentExecutions')})
    def concurrency_quota():
        quota = read(session, 'service-quotas', 'get_service_quota', 'eu-north-1',
                     ServiceCode='lambda', QuotaCode='L-B99A9384')['Quota']
        return {key: quota.get(key) for key in ('ServiceCode', 'QuotaCode', 'Value', 'Adjustable', 'GlobalQuota')}
    attempt('lambdaAppliedConcurrencyQuota', concurrency_quota)
    attempt('subscriptionResourceType', lambda: {'visibility': read(session, 'cloudformation', 'describe_type',
        'us-east-1', Type='RESOURCE', TypeName='AWS::PricingPlanManager::Subscription').get('Visibility')})
    for name, region, method in [('template.yaml', 'eu-north-1', 'get_template_summary'),
                                  ('frontend.yaml', 'us-east-1', 'validate_template')]:
        attempt(name, lambda n=name, r=region, m=method: {'capabilities': read(session, 'cloudformation', m, r,
            TemplateBody=(ROOT/'deploy/serverless'/n).read_text()).get('Capabilities', [])})
    def simulation():
        source = arn
        if ':assumed-role/' in arn:
            role = arn.split(':assumed-role/', 1)[1].rsplit('/', 1)[0].split('/')[-1]
            source = read(session, 'iam', 'get_role', 'us-east-1', RoleName=role)['Role']['Arn']
        if not (':user/' in source or ':role/' in source):
            return {'status': 'unsupported_principal_type'}
        result = read(session, 'iam', 'simulate_principal_policy', 'us-east-1', PolicySourceArn=source,
            ActionNames=['cloudfront:CreateDistribution', 'wafv2:CreateWebACL', 'pricingplanmanager:CreateSubscription'],
            ResourceArns=['*'], ContextEntries=[{'ContextKeyName': 'aws:RequestedRegion',
                'ContextKeyValues': ['us-east-1'], 'ContextKeyType': 'string'}])
        return {'decisions': [{'action': r['EvalActionName'], 'decision': r['EvalDecision'],
            'missingContext': r.get('MissingContextValues', [])} for r in result['EvaluationResults']],
            'scope': 'Coarse wildcard-resource indication only; scoped permissions, SCPs, trust/session policies and CloudFormation execution remain unproven.'}
    attempt('callerCreatePermissionIndications', simulation)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    destination = args.output.resolve()
    if not destination.is_relative_to(ROOT/'.serverless'):
        raise ValueError('report_must_remain_in_ignored_serverless_directory')
    os.environ['AWS_EC2_METADATA_DISABLED'] = 'true'
    import boto3
    try:
        result = collect(boto3.Session(profile_name=args.profile))
    except Exception as error:
        # Configuration/credential-provider failures must also stay redacted.
        result = {'deploymentReady': False, 'checks': {'localConfiguration': {
            'status': 'blocked', 'errorType': type(error).__name__}}}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x', encoding='utf-8') as output:
        output.write(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
