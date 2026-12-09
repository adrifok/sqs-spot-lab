import json
import os
import time

import boto3

QUEUE_URL = os.environ["QUEUE_URL"]
sqs = boto3.client("sqs", region_name=os.environ["AWS_REGION"])


def process(body):
    doc = json.loads(body)
    if "poison" in doc["key"]:
        raise ValueError(f"malformed document: {doc['key']}")
    time.sleep(5)  # stand-in for the OCR / LLM call
    print(f"processed {doc['key']}", flush=True)


while True:
    resp = sqs.receive_message(
        QueueUrl=QUEUE_URL,
        MaxNumberOfMessages=1,  # batch processing time must stay under the 30s visibility timeout
        WaitTimeSeconds=20,
        AttributeNames=["ApproximateReceiveCount"],  # older name, works with the distro boto3
    )
    for msg in resp.get("Messages", []):
        try:
            process(msg["Body"])
            sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=msg["ReceiptHandle"])
        except Exception as e:
            # not deleted: message reappears after visibility timeout, goes to DLQ after maxReceiveCount
            print(f"failed (receive #{msg['Attributes']['ApproximateReceiveCount']}): {e}", flush=True)
