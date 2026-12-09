sqs-spot-lab

A small AWS lab for a resilient document processing pipeline: work queued in
SQS, processed by disposable spot EC2 workers, with failed messages isolated in a
dead-letter queue and alarmed in CloudWatch. All infrastructure is provisioned
with Terraform.

The goal was not the processing itself (the worker just sleeps 5 seconds to stand
in for an OCR or LLM call) but to test how the system behaves when things fail.


Flow

  S3 upload -> Lambda -> SQS "docs" -> spot ASG worker -> delete on success
                                |
                                +-> after 3 failed receives -> SQS "docs-dlq" -> CloudWatch alarm

  Lambda       receives the S3 event and enqueues bucket + key
  docs queue   30s visibility timeout, 20s long polling, SSE enabled
  docs-dlq     redrive policy with maxReceiveCount 3, 14 day retention
  worker       Amazon Linux 2023, systemd service, 100% spot, mixed instance
               types (t3.micro, t3a.micro, t3.small), price-capacity-optimized,
               capacity rebalancing on
  alarm        fires when the DLQ has any visible message


Security

  IMDSv2 required on the workers
  No SSH and no inbound rules; access and logs through SSM
  Separate least-privilege IAM roles: Lambda can only send, worker can only
  receive and delete on its queue
  SQS and S3 encrypted at rest, S3 public access blocked
  Worker runs as a non-root systemd DynamicUser


Failure tests and what I observed

  1. Normal load
     Uploaded 20 files. The single worker drained the queue one message at a
     time, about 5 seconds each. Processing order was not upload order, as
     expected with a standard (non-FIFO) queue.

  2. Poison message
     Uploaded poison-1.txt, which the worker rejects on purpose. It failed on
     receive 1, 2 and 3, then SQS moved it to the DLQ. The DLQ metric showed it
     within about a minute, and the alarm went to ALARM a couple of minutes
     later. CloudWatch SQS metrics lag, so this alarm detects in minutes, not
     seconds.

  3. Redrive before fixing
     Moved the message back from the DLQ to the main queue with
     start-message-move-task. It failed 3 more times and landed in the DLQ
     again. A redrive is only useful after the cause is fixed.

  4. Worker killed mid-batch (simulated spot interruption)
     Uploaded 20 more files and terminated the instance while it was
     processing. Messages in flight were never deleted, so they became
     visible again after the visibility timeout. The ASG launched a replacement,
     which drained the queue to zero. No document was lost and no manual action
     was needed.


Design notes

  Visibility timeout must be longer than the processing time of a whole
  receive batch, not of one message. My first version received 10 messages
  per call at 5 seconds each (about 50 seconds) against a 30 second timeout,
  which would cause duplicate processing with more than one worker. I changed
  it to receive one message at a time.

  SQS is at-least-once delivery. A worker can finish a document and die before
  deleting the message, so processing has to be idempotent.

  The queue holds the state, so workers are disposable. That is what makes
  spot instances safe here.


What production would add

  SIGTERM handling to stop taking new work on spot interruption notice
  Concurrency inside the worker, bounded by API rate limits
  ChangeMessageVisibility heartbeat for long LLM calls
  Autoscaling on backlog per instance, scale to zero when idle
  SNS notification on the alarm, failure destination for the Lambda
  AMI pipeline and ASG instance refresh for patching
  Structured logs, dashboards, alerting on error rate


Run it

  Requirements: Terraform >= 1.5, AWS CLI v2, credentials for an account with a
  default VPC. Default region is eu-central-1 (variable "region").

  terraform init
  terraform plan -out=build/tfplan
  terraform apply build/tfplan

  B=$(terraform output -raw bucket); Q=$(terraform output -raw queue_url); D=$(terraform output -raw dlq_url); DA=$(terraform output -raw dlq_arn)

  Upload test files:
  echo test > doc.txt; for i in $(seq 1 20); do aws s3 cp doc.txt s3://$B/doc-$i.txt --quiet; done

  Watch the queue:
  aws sqs get-queue-attributes --queue-url $Q --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible

  Poison message and DLQ:
  aws s3 cp doc.txt s3://$B/poison-1.txt
  aws sqs get-queue-attributes --queue-url $D --attribute-names ApproximateNumberOfMessages
  aws cloudwatch describe-alarms --alarm-names docs-dlq-not-empty --query 'MetricAlarms[0].StateValue' --output text

  Redrive:
  aws sqs start-message-move-task --source-arn $DA

  Worker logs through SSM:
  I=$(aws autoscaling describe-auto-scaling-instances --query 'AutoScalingInstances[0].InstanceId' --output text)
  C=$(aws ssm send-command --instance-ids $I --document-name AWS-RunShellScript --parameters 'commands=["journalctl -u worker -n 30 --no-pager"]' --query Command.CommandId --output text)
  aws ssm get-command-invocation --command-id $C --instance-id $I --query StandardOutputContent --output text

  Kill the worker mid-batch:
  for i in $(seq 21 40); do aws s3 cp doc.txt s3://$B/doc-$i.txt --quiet; done; aws ec2 terminate-instances --instance-ids $I


Cost and cleanup

  One t3.micro spot instance plus free-tier S3, SQS and Lambda: a few cents for
  a one-hour run. Destroy when done:

  terraform destroy
