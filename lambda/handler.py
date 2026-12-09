import json
import os
import urllib.parse

import boto3

sqs = boto3.client("sqs")
QUEUE_URL = os.environ["QUEUE_URL"]


def handler(event, context):
    for record in event["Records"]:
        bucket = record["s3"]["bucket"]["name"]
        # S3 event keys arrive URL-encoded
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps({"bucket": bucket, "key": key}))
        print(f"enqueued s3://{bucket}/{key}")
