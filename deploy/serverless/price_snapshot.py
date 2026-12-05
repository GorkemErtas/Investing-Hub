"""Read public Stockholm price lists; no account credentials or AWS mutations."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
from urllib.request import urlopen

SERVICES = {
    'AWSLambda': r'(Lambda-GB-Second$|EUN1-Request$)',
    'AmazonApiGateway': r'(ApiGatewayHttp|ApiGatewayHTTP)',
    'AmazonS3': r'(TimedStorage-ByteHrs$|Requests-Tier[12]$)',
    'AmazonCloudWatch': r'(DataProcessing-Bytes$|TimedStorage-ByteHrs$)',
    'AmazonECS': r'(Fargate-vCPU-Hours:perCPU$|Fargate-GB-Hours$)',
    'AmazonECR': r'(TimedStorage-ByteHrs$)',
    'AmazonCloudFront': r'^(EU-DataTransfer-Out-Bytes|EU-Requests-Tier2-HTTPS)$',
}


def fetch(item):
    service, pattern = item
    region_path = '' if service == 'AmazonCloudFront' else 'eu-north-1/'
    url = f'https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{service}/current/{region_path}index.json'
    with urlopen(url, timeout=30) as response:
        data = json.load(response)
    result = []
    for sku, product in data['products'].items():
        attrs = product['attributes']
        if not re.search(pattern, attrs.get('usagetype', '')):
            continue
        for term in data.get('terms', {}).get('OnDemand', {}).get(sku, {}).values():
            for dimension in term['priceDimensions'].values():
                result.append({'usageType': attrs.get('usagetype'), 'operation': attrs.get('operation'),
                               'description': dimension['description'], 'unit': dimension['unit'],
                               'usd': dimension['pricePerUnit']['USD'], 'beginRange': dimension['beginRange'],
                               'endRange': dimension['endRange']})
    return service, {'url': url, 'publicationDate': data['publicationDate'], 'rates': result}


if __name__ == '__main__':
    result = dict(ThreadPoolExecutor(6).map(fetch, SERVICES.items()))
    output = Path('.serverless/pricing.json')
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
