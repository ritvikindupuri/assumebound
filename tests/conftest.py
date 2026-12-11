"""Shared pytest fixtures."""
import sys
import os

# boto3 builds a DynamoDB resource when src.api is imported. Without a region
# that import raises NoRegionError, and unittest.mock then reports
# "module 'src' has no attribute 'api'" because the submodule never binds.
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))
