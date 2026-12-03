import os
import boto3

s3 = boto3.client(
    "s3",
    endpoint_url=os.getenv("R2_ENDPOINT"),
    aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    region_name="auto"
)

bucket = os.getenv("R2_BUCKET_NAME")

try:
    response = s3.list_objects_v2(
        Bucket=bucket,
        MaxKeys=5
    )
    print("R2 connection successful!")
    print("Objects:", response.get("Contents", []))

except Exception as e:
    print("R2 connection failed:", e)
