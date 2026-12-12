"""Cloudflare R2 cleanup for TrendRadar.

Rules (run daily at 06:00 Asia/Shanghai via GitHub Actions):
  1. Delete any object older than MAX_DAYS (3 days).
  2. If the remaining total size still exceeds MAX_BYTES (6 GiB),
     delete the oldest objects until it fits.

Environment:
  S3_BUCKET_NAME, S3_ENDPOINT_URL, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import boto3

MAX_DAYS = 3
MAX_BYTES = 6 * 1024 ** 3  # 6 GiB
BATCH = 1000


def main():
    bucket = os.environ["S3_BUCKET_NAME"]
    endpoint = os.environ["S3_ENDPOINT_URL"]
    access_key = os.environ["S3_ACCESS_KEY_ID"]
    secret_key = os.environ["S3_SECRET_ACCESS_KEY"]

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
    )

    def list_all():
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket):
            for obj in page.get("Contents", []):
                yield obj

    def delete_objects(objs):
        if not objs:
            return 0
        removed = 0
        for i in range(0, len(objs), BATCH):
            chunk = objs[i:i + BATCH]
            s3.delete_objects(
                Bucket=bucket,
                Delete={"Objects": [{"Key": o["Key"]} for o in chunk], "Quiet": True},
            )
            removed += len(chunk)
        return removed

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=MAX_DAYS)

    objects = list(list_all())
    total_size = sum(o["Size"] for o in objects)
    print(f"objects={len(objects)} total={total_size / 1024**3:.2f} GiB")

    # Rule 1: too old
    old = [o for o in objects if o["LastModified"] < cutoff]
    removed_old = delete_objects(old)
    print(f"rule1 (older than {MAX_DAYS} days): deleted {removed_old} objects")

    # Rule 2: still too big -> delete oldest first
    remaining = [o for o in objects if o["LastModified"] >= cutoff]
    remaining.sort(key=lambda o: o["LastModified"])
    remaining_total = sum(o["Size"] for o in remaining)
    to_delete = []
    while remaining_total > MAX_BYTES and remaining:
        obj = remaining.pop(0)
        to_delete.append(obj)
        remaining_total -= obj["Size"]
    removed_size = delete_objects(to_delete)
    print(f"rule2 (cap {MAX_BYTES / 1024**3:.0f} GiB): deleted {removed_size} objects")

    final = remaining_total
    print(f"done. remaining objects={len(remaining)} size={final / 1024**3:.2f} GiB")

    if final > MAX_BYTES:
        print("ERROR: still above cap", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())