"""Evaluate this template's IAM subset offline; not effective account IAM proof."""
import fnmatch
import json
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
        for key, expected in conditions_by_key.items():
            values = expected if isinstance(expected, list) else [expected]
            if operator == 'Null':
                match = (key not in context) == (str(expected).lower() == 'true')
            elif key not in context:
                match = False
            elif operator in ('StringEquals', 'ArnEquals'):
                match = str(context[key]) in map(str, values)
            elif operator == 'ArnLike':
                match = any(fnmatch.fnmatchcase(str(context[key]), pattern) for pattern in values)
            elif operator == 'Bool':
                match = str(context[key]).lower() == str(expected).lower()
            else:
                raise ValueError('unsupported_iam_condition: '+operator)
            if not match:
                return False
    return True


def matches(statement, action, resource, context):
    actions = statement['Action'] if isinstance(statement['Action'], list) else [statement['Action']]
    resources = statement['Resource'] if isinstance(statement['Resource'], list) else [statement['Resource']]
    return (any(fnmatch.fnmatchcase(action.lower(), a.lower()) for a in actions) and
            any(fnmatch.fnmatchcase(resource, r) for r in resources) and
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
        actual = decision(template, role, action, resource, context)
        if (actual == 'allowed') != expected:
            raise AssertionError((role, action, resource, expected, actual))
        cases.append({'role': role, 'action': action, 'resource': resource, 'decision': actual})
    public = ['publications/minute/current.json', 'publications/daily/current.json',
              'publications/minute/generations/id/forecasts-v2.json',
              'publications/minute/generations/id/objective-forecasts.json',
              'publications/daily/generations/id/predictions.json']
    model = 'models/'+'a'*64+'/local/selected.json'
    state = 'publications/daily/generations/id/state.sqlite3'
    create, update = {'s3:if-none-match': '*'}, {'s3:if-match': 'etag'}
    for key in public:
        case('ApiRole', 's3:GetObject', key, True)
        case('ApiRole', 's3:PutObject', key, False, create)
    for key in (model, state):
        case('ApiRole', 's3:GetObject', key, False)
        case('ApiRole', 's3:PutObject', key, False, create)
    case('ApiRole', 's3:PutObject', 'limits/public/key.json', True, create)
    case('ApiRole', 's3:PutObject', 'limits/public/key.json', True, update)
    for role, kind, other in [('MinuteRole', 'minute', 'daily'), ('DailyRole', 'daily', 'minute')]:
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
    case('MinuteSchedulerRole', 'lambda:InvokeFunction', VALUES['MinuteFunction.Arn'], True, absolute=True)
    case('MinuteSchedulerRole', 'lambda:InvokeFunction', VALUES['ApiFunction.Arn'], False, absolute=True)
    case('DailySchedulerRole', 'ecs:RunTask', VALUES['DailyTask'], True,
         {'ecs:cluster': VALUES['DailyCluster.Arn']}, absolute=True)
    case('DailySchedulerRole', 'ecs:RunTask', VALUES['DailyTask'], False,
         {'ecs:cluster': 'arn:aws:ecs:eu-north-1:111122223333:cluster/another'}, absolute=True)
    for role in ('DailyRole', 'DailyExecutionRole'):
        case('DailySchedulerRole', 'iam:PassRole', VALUES[role+'.Arn'], True,
             {'iam:PassedToService': 'ecs-tasks.amazonaws.com'}, absolute=True)
        case('DailySchedulerRole', 'iam:PassRole', VALUES[role+'.Arn'], False,
             {'iam:PassedToService': 'lambda.amazonaws.com'}, absolute=True)
    props = template['Resources']['Publications']['Properties']
    assert props['VersioningConfiguration']['Status'] == 'Enabled'
    assert all(row['Prefix'] == 'limits/' for row in props['LifecycleConfiguration']['Rules'])
    return {'scope': 'offline resolved template; IAM subset evaluator; excludes account SCP/boundary/session policies',
            'passed': len(cases), 'cases': cases}


if __name__ == '__main__':
    template = yaml.load((Path(__file__).parent/'template.yaml').read_text(), Loader=CloudFormationLoader)
    result = audit(template)
    print(json.dumps({k: v for k, v in result.items() if k != 'cases'}))
