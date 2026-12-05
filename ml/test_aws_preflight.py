"""No account, network, credentials or cloud mutations in these tests."""
import json
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.serverless.aws_preflight import read, collect, all_pages


class AwsPreflightTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Authenticated probe fixture requires PyYAML')
    def test_successful_reads_keep_identity_tokens_balances_and_resource_arns_out_of_report(self):
        session = Mock(region_name='eu-north-1')
        session.get_credentials.return_value.method = 'sso'
        def api(_session, service, method, _region, **kwargs):
            if service == 'sts': return {'Account': '123456789012', 'Arn': 'arn:aws:iam::123456789012:user/SENSITIVE_NAME', 'SecretAccessKey': 'SENSITIVE_KEY'}
            if service == 'freetier': return {'accountPlanType': 'PAID', 'accountPlanStatus': 'ACTIVE', 'accountPlanRemainingCredits': 'SENSITIVE_BALANCE'}
            if service == 'pricing-plan-manager': return {'subscriptionSummaries': [{'planFamily': 'CloudFront', 'planTier': 'FREE', 'status': 'ACTIVE', 'arn': 'SENSITIVE_ARN'}]}
            if service == 'acm': return {'CertificateSummaryList': [{'DomainName': 'investinghub.gorkemertas.com', 'Status': 'ISSUED', 'CertificateArn': 'SENSITIVE_CERTIFICATE'}]}
            if service == 'wafv2': return {'Capacity': 2}
            if service == 'lambda': return {'AccountLimit': {'ConcurrentExecutions': 1000, 'UnreservedConcurrentExecutions': 999, 'SecretAccessKey': 'SENSITIVE_VALUE'}}
            if service == 'service-quotas':
                self.assertEqual((_region, kwargs), ('eu-north-1', {'ServiceCode': 'lambda', 'QuotaCode': 'L-B99A9384'}))
                return {'Quota': {'ServiceCode': 'lambda', 'QuotaCode': 'L-B99A9384', 'Value': 1000,
                                 'Adjustable': True, 'GlobalQuota': False, 'QuotaArn': 'SENSITIVE_QUOTA_ARN'}}
            if service == 'cloudformation': return {'Capabilities': ['CAPABILITY_IAM'], 'Visibility': 'PUBLIC'}
            if service == 'iam': return {'EvaluationResults': [{'EvalActionName': 'pricingplanmanager:CreateSubscription', 'EvalDecision': 'allowed'}]}
            raise AssertionError('unreviewed_service')
        with patch('deploy.serverless.aws_preflight.read', side_effect=api):
            result = collect(session)
        encoded = json.dumps(result)
        self.assertNotIn('SENSITIVE', encoded)
        self.assertNotIn('123456789012', encoded)
        self.assertEqual(result['checks']['identity']['accountMasked'], '********9012')
        self.assertEqual(result['checks']['subscriptions']['result']['freeSubscriptions'], 1)
        self.assertEqual(result['checks']['lambdaAppliedConcurrencyQuota']['result'], {
            'ServiceCode': 'lambda', 'QuotaCode': 'L-B99A9384', 'Value': 1000,
            'Adjustable': True, 'GlobalQuota': False})
        self.assertFalse(result['deploymentReady'])

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Authenticated probe fixture requires PyYAML')
    def test_unavailable_quota_remains_unverified_and_does_not_stop_other_reads(self):
        session = Mock(region_name='eu-north-1')
        session.get_credentials.return_value.method = 'shared-credentials-file'
        def api(_session, service, method, _region, **kwargs):
            if service == 'sts': return {'Account': '123456789012', 'Arn': 'arn:aws:iam::123456789012:user/test'}
            if service == 'service-quotas': raise RuntimeError('SENSITIVE_QUOTA_ERROR')
            if service == 'lambda': return {'AccountLimit': {'ConcurrentExecutions': 10, 'UnreservedConcurrentExecutions': 10}}
            if service == 'cloudformation': return {'Visibility': 'PUBLIC'}
            raise RuntimeError('SENSITIVE_OTHER_ERROR')
        with patch('deploy.serverless.aws_preflight.read', side_effect=api):
            result = collect(session)
        self.assertEqual(result['checks']['lambdaAppliedConcurrencyQuota'], {
            'status': 'unverified', 'errorType': 'RuntimeError'})
        self.assertEqual(result['checks']['lambdaLimits']['result']['ConcurrentExecutions'], 10)
        self.assertEqual(result['checks']['subscriptionResourceType']['status'], 'read_succeeded')
        self.assertFalse(result['deploymentReady'])
        self.assertNotIn('SENSITIVE', json.dumps(result))

    def test_mutations_are_rejected_before_client_construction(self):
        session = Mock()
        for service, method in [('pricing-plan-manager', 'create_subscription'),
                ('pricing-plan-manager', 'approve_paid_subscription'), ('wafv2', 'create_web_acl'),
                ('cloudformation', 'create_change_set'), ('s3', 'delete_object'), ('lambda', 'invoke'),
                ('lambda', 'put_function_concurrency'), ('lambda', 'delete_function_concurrency'),
                ('service-quotas', 'request_service_quota_increase'), ('freetier', 'upgrade_account_plan')]:
            with self.assertRaisesRegex(ValueError, 'forbidden'):
                read(session, service, method, 'us-east-1')
        session.client.assert_not_called()

    def test_missing_credentials_never_contacts_aws(self):
        session = Mock(region_name=None)
        session.get_credentials.return_value = None
        result = collect(session)
        self.assertFalse(result['deploymentReady'])
        self.assertEqual(result['checks']['credentials']['reason'], 'no_local_aws_credentials')
        session.client.assert_not_called()

    def test_identity_failures_never_log_credentials_or_exception_text(self):
        session = Mock(region_name='eu-north-1')
        session.get_credentials.return_value.method = 'shared-credentials-file'
        with patch('deploy.serverless.aws_preflight.read', side_effect=RuntimeError('SENSITIVE_SESSION_TOKEN')):
            result = collect(session)
        self.assertNotIn('SENSITIVE_SESSION_TOKEN', json.dumps(result))
        self.assertEqual(result['checks']['identity']['errorType'], 'RuntimeError')

    def test_pagination_does_not_treat_first_page_as_available_quota(self):
        with patch('deploy.serverless.aws_preflight.read', side_effect=[
                {'subscriptionSummaries': [1], 'nextToken': 'next'}, {'subscriptionSummaries': [2]}]) as api:
            self.assertEqual(all_pages(None, 'pricing-plan-manager', 'list_subscriptions', 'us-east-1', 'subscriptionSummaries', 'nextToken'), [1, 2])
            self.assertEqual(api.call_args.kwargs['nextToken'], 'next')
        with patch('deploy.serverless.aws_preflight.read', return_value={'nextToken': 'repeat'}):
            with self.assertRaisesRegex(ValueError, 'repeated_pagination'):
                all_pages(None, 'pricing-plan-manager', 'list_subscriptions', 'us-east-1', 'subscriptionSummaries', 'nextToken')
