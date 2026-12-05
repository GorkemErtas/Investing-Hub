"""Evaluate this template's IAM subset offline; not effective account IAM proof."""
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from deploy.serverless.check_security import CloudFormationLoader
import yaml

VALUES = {
    'AWS::Partition': 'aws', 'AWS::Region': 'eu-north-1', 'AWS::AccountId': '111122223333',
    'ModelManifestSha256': 'a'*64, 'Publications.Arn': 'arn:aws:s3:::isolated-release-test',
    'InferenceRepositoryArn': 'arn:aws:ecr:eu-north-1:111122223333:repository/investinghub-serverless-dev',
    'DailyTask': 'arn:aws:ecs:eu-north-1:111122223333:task-definition/isolated-daily:1',
    'DailyCluster.Arn': 'arn:aws:ecs:eu-north-1:111122223333:cluster/isolated-daily',
    **{name+'.Arn': f'arn:aws:iam::111122223333:role/{name}' for name in ('DailyRole', 'DailyExecutionRole')},
    **{name+'.Arn': f'arn:aws:lambda:eu-north-1:111122223333:function/{name}' for name in ('ApiFunction', 'MinuteFunction')},
    **{name+'.Arn': f'arn:aws:logs:eu-north-1:111122223333:log-group:{name}:*' for name in ('ApiLogs', 'MinuteLogs', 'DailyLogs')},
}


def wildcard_match(value, pattern):
    # IAM wildcards are only * and ?; shell character classes are literal.
    return re.fullmatch(re.escape(pattern).replace(r'\*', '.*').replace(r'\?', '.'),
                        value, flags=re.DOTALL) is not None


def resolve(value):
    if isinstance(value, list):
        return [resolve(v) for v in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {'Ref'}:
        return VALUES[value['Ref']]
    if set(value) == {'Fn::GetAtt'}:
        key = value['Fn::GetAtt']
        return VALUES['.'.join(key) if isinstance(key, list) else key]
    if set(value) == {'Fn::Sub'} and isinstance(value['Fn::Sub'], str):
        return re.sub(r'\$\{([^}]+)\}', lambda m: VALUES[m[1]], value['Fn::Sub'])
    return {key: resolve(item) for key, item in value.items()}


def conditions_match(conditions, context):
    for operator, conditions_by_key in conditions.items():
        if operator not in ('Null', 'StringEquals', 'ArnEquals', 'StringLike', 'ArnLike', 'Bool', 'NumericEquals'):
            raise ValueError('unsupported_iam_condition: '+operator)
        for key, expected in conditions_by_key.items():
            values = expected if isinstance(expected, list) else [expected]
            if operator == 'Null':
                match = (key not in context) == (str(expected).lower() == 'true')
            elif key not in context:
                match = False
            elif operator in ('StringEquals', 'ArnEquals'):
                match = str(context[key]) in map(str, values)
            elif operator in ('ArnLike', 'StringLike'):
                match = any(wildcard_match(str(context[key]), str(pattern)) for pattern in values)
            elif operator == 'Bool':
                match = str(context[key]).lower() == str(expected).lower()
            elif operator == 'NumericEquals':
                try:
                    actual = Decimal(str(context[key]))
                    numbers = [Decimal(str(value)) for value in values]
                    match = actual.is_finite() and any(number.is_finite() and actual == number for number in numbers)
                except InvalidOperation:
                    match = False
            else:
                raise ValueError('unsupported_iam_condition: '+operator)
            if not match:
                return False
    return True


def matches(statement, action, resource, context):
    actions = statement['Action'] if isinstance(statement['Action'], list) else [statement['Action']]
    resources = statement['Resource'] if isinstance(statement['Resource'], list) else [statement['Resource']]
    return (any(wildcard_match(action.lower(), a.lower()) for a in actions) and
            any(wildcard_match(resource, r) for r in resources) and
            conditions_match(statement.get('Condition', {}), context))


def decision(template, role, action, resource, context=None):
    context = {'aws:SecureTransport': True, **(context or {})}
    policies = template['Resources'][role]['Properties']['Policies']
    identity = [resolve(s) for p in policies for s in p['PolicyDocument']['Statement']]
    bucket = resolve(template['Resources']['BucketPolicy']['Properties']['PolicyDocument']['Statement'])
    applicable = [s for s in [*identity, *bucket] if matches(s, action, resource, context)]
    if any(s['Effect'] == 'Deny' for s in applicable):
        return 'explicitDeny'
    return 'allowed' if any(s['Effect'] == 'Allow' for s in applicable) else 'implicitDeny'


def audit(template):
    bucket = VALUES['Publications.Arn']
    cases = []
    def case(role, action, suffix, expected, context=None, absolute=False):
        resource = suffix if absolute else bucket+'/'+suffix
        if action == 's3:ListBucket':
            context = {'s3:max-keys': 1, **(context or {})}
        actual = decision(template, role, action, resource, context)
        if (actual == 'allowed') != expected:
            raise AssertionError((role, action, resource, expected, actual))
        cases.append({'role': role, 'action': action, 'resource': resource,
                      'context': context or {}, 'decision': actual})
    public = ['publications/minute/current.json', 'publications/daily/current.json',
              'publications/minute/generations/id/forecasts-v2.json',
              'publications/minute/generations/id/objective-forecasts.json',
              'publications/daily/generations/id/predictions.json']
    model = 'models/'+'a'*64+'/local/selected.json'
    state = 'publications/daily/generations/id/state.sqlite3'
    create, update = {'s3:if-none-match': '*'}, {'s3:if-match': 'etag'}
    manifest = 'models/'+'a'*64+'/manifest.json'
    # Actual probe Prefix values, plus broad/root/cross-role/wrong-pin attempts.
    # No prefix is deliberately distinct from an explicitly empty prefix.
    api_prefixes = [*public, 'limits/public/', 'limits/public/key.json',
                    'publications/minute/generations/nested/id/forecasts-v2.json']
    minute_prefixes = [manifest, model, 'models/'+'a'*64+'/local/',
                       'publications/minute/', 'publications/minute/current.json',
                       'publications/minute/generations/id/data.json']
    denied_prefixes = ['', '/', '*', 'publications/', 'publications/minute',
                       'publications/daily/', 'limits/', 'limits/private/key.json',
                       'models/', 'models/'+'a'*64+'/',
                       manifest.replace('a'*64, 'b'*64), model.replace('a'*64, 'b'*64),
                       state, 'Publications/minute/current.json',
                       'limits/publicity/key.json', 'publications/minutely/current.json']
    for role, allowed in [('ApiRole', api_prefixes), ('MinuteRole', minute_prefixes)]:
        for prefix in sorted(set(api_prefixes + minute_prefixes + denied_prefixes)):
            expected = (prefix in api_prefixes if role == 'ApiRole' else
                        prefix == manifest or prefix.startswith('models/'+'a'*64+'/local/') or
                        prefix.startswith('publications/minute/'))
            case(role, 's3:ListBucket', bucket, expected,
                 {'s3:prefix': prefix}, absolute=True)
        case(role, 's3:ListBucket', bucket, False, absolute=True)
        for max_keys in (0, 2, 1000, '2', None):
            case(role, 's3:ListBucket', bucket, False,
                 {'s3:prefix': allowed[0], 's3:max-keys': max_keys}, absolute=True)
        assert decision(template, role, 's3:ListBucket', bucket,
                        {'s3:prefix': allowed[0]}) == 'implicitDeny'
        for prefix in allowed:
            case(role, 's3:ListBucket', bucket, False,
                 {'s3:prefix': prefix, 'aws:SecureTransport': False}, absolute=True)
            case(role, 's3:ListBucket', bucket+'-other', False,
                 {'s3:prefix': prefix}, absolute=True)
        case(role, 's3:ListBucketVersions', bucket, False,
             {'s3:prefix': allowed[0]}, absolute=True)
        case(role, 's3:ListAllMyBuckets', '*', False, absolute=True)
    for key in public:
        case('ApiRole', 's3:GetObject', key, True)
        case('ApiRole', 's3:PutObject', key, False, create)
    for key in (model, state):
        case('ApiRole', 's3:GetObject', key, False)
        case('ApiRole', 's3:PutObject', key, False, create)
    case('ApiRole', 's3:PutObject', 'limits/public/key.json', True, create)
    case('ApiRole', 's3:PutObject', 'limits/public/key.json', True, update)
    case('ApiRole', 's3:PutObject', 'limits/public/key.json', True)
    case('ApiRole', 's3:GetObject', 'limits/public/key.json', True)
    case('ApiRole', 's3:GetObject', manifest, False)
    case('MinuteRole', 's3:GetObject', manifest, True)
    for role, key in [('ApiRole', public[0]), ('MinuteRole', model)]:
        for action in ('s3:DeleteObject', 's3:DeleteObjectVersion', 's3:GetObjectVersion'):
            case(role, action, key, False)
        case(role, 's3:GetObject', key, False, {'aws:SecureTransport': False})
        case(role, 's3:GetObject', bucket+'-other/'+key, False, absolute=True)
    for key in ('limits/private/key.json', 'limits/publicity/key.json'):
        for action in ('s3:GetObject', 's3:PutObject'):
            case('ApiRole', action, key, False)
    # Discovery permissions must never condition or broaden object operations.
    case('ApiRole', 's3:GetObject', model, False, {'s3:prefix': 'limits/public/'})
    case('MinuteRole', 's3:GetObject', model, True, {'s3:prefix': ''})
    case('MinuteRole', 's3:GetObject', 'publications/minute/current.json', True)
    # Exercise every existing object resource pattern independently of listing
    # conditions, including the broad minute publication operations.
    unrelated_listing = {'s3:prefix': '', 's3:max-keys': 1000}
    for key in (manifest, model, model.replace('local/selected', 'local/nested/selected'),
                'publications/minute/generations/id/data.json',
                'publications/minute/checkpoint.json'):
        case('MinuteRole', 's3:GetObject', key, True, unrelated_listing)
    for key in ('publications/minute/checkpoint.json', 'publications/minute/nested/checkpoint.json'):
        for context in ({}, create, update):
            case('MinuteRole', 's3:PutObject', key, True, context)
    for role, keys in [('ApiRole', [*public, 'limits/public/key.json']),
                       ('MinuteRole', [manifest, model, 'publications/minute/current.json',
                                       'publications/minute/generations/id/data.json'])]:
        for key in keys:
            case(role, 's3:GetObject', key, True, unrelated_listing)
    case('MinuteRole', 's3:GetObject', state, False)
    for role, kind, other in [('MinuteRole', 'minute', 'daily')]:
        case(role, 's3:GetObject', model, True)
        case(role, 's3:GetObject', 'models/'+'a'*64+'/daily-state.sqlite3', kind == 'daily')
        case(role, 's3:GetObject', model.replace('a'*64, 'b'*64), False)
        case(role, 's3:PutObject', model, False, create)
        case(role, 's3:PutObject', f'publications/{kind}/generations/id/data.json', True, create)
        case(role, 's3:PutObject', f'publications/{kind}/generations/id/data.json', False)
        case(role, 's3:PutObject', f'publications/{kind}/generations/id/data.json', False, update)
        case(role, 's3:PutObject', f'publications/{other}/generations/id/data.json', False, create)
        case(role, 's3:PutObject', f'publications/{kind}/current.json', True, create)
        case(role, 's3:PutObject', f'publications/{kind}/current.json', True, update)
        case(role, 's3:PutObject', f'publications/{kind}/current.json', False)
        case(role, 's3:PutObject', f'publications/{other}/current.json', False, update)
        for action in ('s3:DeleteObject', 's3:DeleteObjectVersion'):
            case(role, action, f'publications/{kind}/generations/id/data.json', False)
        case(role, 's3:GetObject', model, False, {'aws:SecureTransport': False})
    props = template['Resources']['Publications']['Properties']
    assert props['VersioningConfiguration']['Status'] == 'Enabled'
    assert all(row['Prefix'] == 'limits/' for row in props['LifecycleConfiguration']['Rules'])
    return {'scope': 'offline resolved template; IAM subset evaluator; excludes account SCP/boundary/session policies',
            'passed': len(cases), 'cases': cases}


if __name__ == '__main__':
    template = yaml.load((Path(__file__).parent/'template.yaml').read_text(), Loader=CloudFormationLoader)
    result = audit(template)
    print(json.dumps({k: v for k, v in result.items() if k != 'cases'}))
