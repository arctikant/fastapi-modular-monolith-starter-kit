import aioboto3

from app.core.configs import app_config

s3_session = aioboto3.Session(
    aws_access_key_id=app_config.S3_ACCESS_KEY or None,
    aws_secret_access_key=app_config.S3_SECRET_KEY or None,
    region_name=app_config.S3_REGION,
)
