import {
  GetObjectCommand,
  ListObjectsV2Command,
  PutObjectCommand,
  S3Client,
} from "@aws-sdk/client-s3";
import { Readable } from "node:stream";

export interface ObjectStore {
  get(
    key: string,
    limit: number,
  ): Promise<{ bytes: Buffer; etag: string } | undefined>;
  put(key: string, bytes: Buffer, etag?: string): Promise<boolean>;
}

export function createS3Objects(bucket: string): ObjectStore {
  const client = new S3Client({ maxAttempts: 2 });
  return {
    async get(key, limit) {
      try {
        const result = await client.send(
          new GetObjectCommand({ Bucket: bucket, Key: key }),
          { abortSignal: AbortSignal.timeout(3000) },
        );
        if (
          !result.Body ||
          !result.ETag ||
          (result.ContentLength ?? Infinity) > limit
        ) {
          if (result.Body instanceof Readable) result.Body.destroy();
          throw Error("Invalid object size or identity");
        }
        const chunks: Buffer[] = [];
        let size = 0;
        for await (const chunk of result.Body as AsyncIterable<Uint8Array>) {
          size += chunk.length;
          if (size > limit) {
            if (result.Body instanceof Readable) result.Body.destroy();
            throw Error("Oversized object");
          }
          chunks.push(Buffer.from(chunk));
        }
        if (size !== result.ContentLength) throw Error("Truncated object");
        return { bytes: Buffer.concat(chunks), etag: result.ETag };
      } catch (error) {
        if ((error as { name?: string }).name === "NoSuchKey") return undefined;
        if ((error as { name?: string }).name === "AccessDenied") {
          // Prefix-conditioned ListBucket need not give GET a missing-key 404.
          // General-purpose S3 buckets list lexically: an existing exact key
          // comes first. One authorized, bounded probe can prove absence.
          const result = await client.send(
            new ListObjectsV2Command({ Bucket: bucket, Prefix: key, MaxKeys: 1 }),
            { abortSignal: AbortSignal.timeout(3000) },
          );
          const keys = result.Contents ?? [];
          if (
            result.KeyCount === keys.length &&
            keys.length <= 1 &&
            !(keys.length === 0 && result.IsTruncated) &&
            keys.every((item) => item.Key?.startsWith(key)) &&
            !keys.some((item) => item.Key === key)
          )
            return undefined;
        }
        throw error;
      }
    },
    async put(key, bytes, etag) {
      try {
        await client.send(
          new PutObjectCommand({
            Bucket: bucket,
            Key: key,
            Body: bytes,
            ContentType: "application/json",
            ...(etag ? { IfMatch: etag } : { IfNoneMatch: "*" }),
          }),
          { abortSignal: AbortSignal.timeout(3000) },
        );
        return true;
      } catch (error) {
        if (
          [409, 412].includes(
            (error as { $metadata?: { httpStatusCode?: number } }).$metadata
              ?.httpStatusCode ?? 0,
          )
        )
          return false;
        throw error;
      }
    },
  };
}
