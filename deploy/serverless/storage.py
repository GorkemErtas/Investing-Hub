"""Bounded S3 reads, immutable generations and ETag-fenced scheduled jobs."""
import hashlib
import json
import time
from uuid import uuid4


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Objects:
    def __init__(self, client, bucket):
        self.client, self.bucket = client, bucket

    def get(self, key, limit=2*1024*1024+1024):
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey:
            return None
        except Exception as error:
            if getattr(error, 'response', {}).get('Error', {}).get('Code') != 'AccessDenied':
                raise
            # A prefix-conditioned ListBucket grant may leave missing GETs at
            # 403. General-purpose S3 listing is lexical, so an existing exact
            # key is first. Never interpret a denied/failed probe as absence.
            probe = self.client.list_objects_v2(Bucket=self.bucket, Prefix=key, MaxKeys=1)
            keys = probe.get('Contents', [])
            if (probe.get('KeyCount') == len(keys) and len(keys) <= 1 and
                    not (not keys and probe.get('IsTruncated')) and
                    all(item.get('Key', '').startswith(key) for item in keys) and
                    not any(item.get('Key') == key for item in keys)):
                return None
            raise
        with result['Body'] as stream:
            if result['ContentLength'] > limit:
                raise ValueError('object_too_large')
            raw = stream.read(limit+1)
        if len(raw) > limit or len(raw) != result['ContentLength']:
            raise ValueError('object_size_mismatch')
        return raw, result['ETag']

    def put(self, key, raw, etag=None):
        try:
            result = self.client.put_object(Bucket=self.bucket, Key=key, Body=raw,
                ContentType='application/json' if key.endswith('.json') else 'application/octet-stream',
                **({'IfMatch': etag} if etag else {'IfNoneMatch': '*'}))
            return result['ETag']
        except Exception as error:
            if getattr(error, 'response', {}).get('ResponseMetadata', {}).get('HTTPStatusCode') in (409, 412):
                return None
            raise


class Job:
    def __init__(self, objects, kind, slot, lease_seconds, clock=time.time):
        if kind not in ('minute', 'daily'):
            raise ValueError('invalid_job')
        self.objects, self.kind, self.slot, self.clock = objects, kind, slot, clock
        self.key = f'publications/{kind}/current.json'
        self.lease_seconds, self.etag, self.prior = lease_seconds, None, None
        self.claim, self.until = None, None

    def acquire(self):
        found = self.objects.get(self.key, 16384)
        prior = json.loads(found[0]) if found else {}
        lease = prior.get('lease') or {}
        high_water = max(prior.get('attemptedSlot', ''), prior.get('slot', ''), lease.get('slot', ''))
        if (self.slot <= prior.get('slot', '') or self.slot < high_water or
                lease.get('until', 0) > self.clock()):
            return False
        self.until = self.clock()+self.lease_seconds
        claim = {**prior, 'attemptedSlot': self.slot,
                 'lease': {'owner': uuid4().hex, 'slot': self.slot, 'until': self.until}}
        self.etag = self.objects.put(self.key, encode(claim), found[1] if found else None)
        self.prior, self.claim = prior, claim
        return bool(self.etag)

    def commit(self, generation):
        if not self.etag:
            raise ValueError('job_not_acquired')
        if self.clock() >= self.until:
            raise ValueError('job_lease_expired')
        result = self.objects.put(self.key, encode({'slot': self.slot, 'attemptedSlot': self.slot,
                                  'lease': None, 'generation': generation}), self.etag)
        if not result:
            raise ValueError('job_fence_lost')
        self.etag = None

    def release(self):
        if self.etag:
            self.objects.put(self.key, encode({**self.claim, 'lease': None}), self.etag)
            self.etag = None

    def immutable(self, name, raw):
        key = f'publications/{self.kind}/generations/{uuid4()}/{name}'
        if not self.objects.put(key, raw):
            raise ValueError('immutable_object_collision')
        return {'key': key, 'sha256': sha(raw)}


def envelope(raw):
    value = json.loads(raw)
    if not isinstance(value['payload'], str) or sha(value['payload'].encode()) != value['sha256']:
        raise ValueError('invalid_publication_checksum')
    return json.loads(value['payload'])
