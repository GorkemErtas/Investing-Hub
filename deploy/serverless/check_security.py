"""Offline guardrails supplement cfn-lint; not a substitute for IAM Access Analyzer."""
import json
from pathlib import Path
import yaml


class CloudFormationLoader(yaml.SafeLoader):
    pass


def intrinsic(loader, tag, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node)
    else:
        value = loader.construct_mapping(node)
    return {tag if tag == 'Ref' else 'Fn::'+tag: value}


CloudFormationLoader.add_multi_constructor('!', intrinsic)


def check(template):
    resources = template['Resources']
    for name, resource in resources.items():
        kind, props = resource['Type'], resource.get('Properties', {})
        assert kind not in ('AWS::EC2::Instance', 'AWS::ECS::Service', 'AWS::Route53::RecordSet', 'AWS::EC2::NatGateway', 'AWS::ECS::Cluster', 'AWS::ECS::TaskDefinition', 'AWS::Scheduler::Schedule', 'AWS::Scheduler::ScheduleGroup', 'AWS::RDS::DBInstance'), name
        if kind == 'AWS::Logs::LogGroup':
            assert 1 <= props['RetentionInDays'] <= 30, name
        if kind == 'AWS::Serverless::Function':
            assert props['Timeout'] <= 900 and props['ReservedConcurrentExecutions'] <= 10, name
            assert 'Role' in props and 'VpcConfig' not in props, name
        if kind == 'AWS::Scheduler::Schedule':
            assert props['State'] == {'Ref': 'ScheduleState'}, name
        if kind == 'AWS::IAM::Role':
            assert not props.get('ManagedPolicyArns'), name
            for policy in props.get('Policies', []):
                for row in policy['PolicyDocument']['Statement']:
                    actions = row['Action'] if isinstance(row['Action'], list) else [row['Action']]
                    assert all('*' not in action for action in actions), (name, actions)
                    if row['Resource'] == '*':
                        assert actions == ['ecr:GetAuthorizationToken'], (name, actions)
                    if 'iam:PassRole' in actions:
                        assert row['Condition']['StringEquals']['iam:PassedToService'] == 'ecs-tasks.amazonaws.com', name
                    assert not any(a.startswith(('ec2:', 'route53:')) or a in ('s3:DeleteObject', 's3:DeleteObjectVersion') for a in actions), name
    bucket = resources['Publications']
    assert bucket['DeletionPolicy'] == bucket['UpdateReplacePolicy'] == 'Retain'
    assert all(bucket['Properties']['PublicAccessBlockConfiguration'].values())
    # Prefix-scoped discovery supports bounded missing-key probes. Object
    # permissions stay in separate statements, without s3:prefix conditions.
    prefixes = {
        'ApiRole': ['publications/minute/current.json', 'publications/daily/current.json',
                    'publications/minute/generations/*/forecasts-v2.json',
                    'publications/minute/generations/*/objective-forecasts.json',
                    'publications/daily/generations/*/predictions.json', 'limits/public/*'],
        'MinuteRole': [{'Fn::Sub': 'models/${ModelManifestSha256}/manifest.json'},
                       {'Fn::Sub': 'models/${ModelManifestSha256}/local/*'}, 'publications/minute/*'],
    }
    for role, allowed in prefixes.items():
        rows = [row for p in resources[role]['Properties']['Policies'] for row in p['PolicyDocument']['Statement']]
        listing = [row for row in rows if 's3:ListBucket' in
                   (row['Action'] if isinstance(row['Action'], list) else [row['Action']])]
        assert len(listing) == 1, role
        assert listing[0] == {'Effect': 'Allow', 'Action': 's3:ListBucket',
                              'Resource': {'Fn::GetAtt': 'Publications.Arn'},
                              'Condition': {'StringLike': {'s3:prefix': allowed},
                                            'NumericEquals': {'s3:max-keys': 1}}}, role
    assert template['Parameters']['EnableInference']['Default'] == 'false'
    assert resources['MinuteFunction']['Condition'] == 'InferenceEnabled'
    assert all('ProvisionedConcurrencyConfig' not in r.get('Properties', {}) for r in resources.values())
    return {'status': 'passed', 'resources': len(resources), 'scope': 'offline structural guardrails'}


def check_frontend(template):
    resources = template['Resources']
    assert resources['FreePlan']['Properties']['PlanTier'] == 'FREE'
    assert resources['FreePlan']['Properties']['PlanFamily'] == 'CloudFront'
    assert len(resources['FreePlan']['Properties']['ResourceArns']) == 2
    assert resources['WebAcl']['Properties']['Scope'] == 'CLOUDFRONT'
    assert all(resources['Website']['Properties']['PublicAccessBlockConfiguration'].values())
    assert resources['Website']['DeletionPolicy'] == resources['Website']['UpdateReplacePolicy'] == 'Retain'
    distribution = resources['Distribution']['Properties']['DistributionConfig']
    assert 'WebACLId' in distribution and 'Aliases' in distribution
    assert 'WebsiteConfiguration' not in resources['Website']['Properties']
    assert all('OriginAccessControlId' in origin and not origin['S3OriginConfig']['OriginAccessIdentity'] for origin in distribution['Origins'])
    assert distribution['DefaultCacheBehavior']['ViewerProtocolPolicy'] == 'redirect-to-https'
    assert 'CachePolicyId' in distribution['DefaultCacheBehavior']
    assert all('AWS::Route53' not in resource['Type'] for resource in resources.values())
    rows = resources['WebsitePolicy']['Properties']['PolicyDocument']['Statement']
    allow = next(row for row in rows if row['Effect'] == 'Allow')
    assert allow['Principal'] == {'Service': 'cloudfront.amazonaws.com'}
    assert allow['Action'] == 's3:GetObject' and 'AWS:SourceArn' in allow['Condition']['StringEquals']
    assert resources['OriginAccess']['Properties']['OriginAccessControlConfig']['SigningBehavior'] == 'always'
    return {'status': 'passed', 'resources': len(resources), 'scope': 'private OAC frontend and explicit FREE subscription'}


if __name__ == '__main__':
    template = yaml.load((Path(__file__).parent/'template.yaml').read_text(), Loader=CloudFormationLoader)
    print(json.dumps(check(template)))
    frontend = yaml.load((Path(__file__).parent/'frontend.yaml').read_text(), Loader=CloudFormationLoader)
    print(json.dumps(check_frontend(frontend)))
