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
        assert kind not in ('AWS::EC2::Instance', 'AWS::ECS::Service', 'AWS::Route53::RecordSet', 'AWS::EC2::NatGateway'), name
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
    # Missing initial keys must be distinguishable from an IAM denial. Without
    # ListBucket S3 returns 403, preventing safe first-counter/head creation.
    for role in ('ApiRole', 'MinuteRole', 'DailyRole'):
        rows = [row for p in resources[role]['Properties']['Policies'] for row in p['PolicyDocument']['Statement']]
        assert any(row['Action'] == 's3:ListBucket' and row['Resource'] == {'Fn::GetAtt': 'Publications.Arn'} for row in rows), role
    assert template['Parameters']['ScheduleState']['Default'] == 'DISABLED'
    return {'status': 'passed', 'resources': len(resources), 'scope': 'offline structural guardrails'}


if __name__ == '__main__':
    template = yaml.load((Path(__file__).parent/'template.yaml').read_text(), Loader=CloudFormationLoader)
    print(json.dumps(check(template)))
