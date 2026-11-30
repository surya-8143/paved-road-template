"""AWS service emulation; never a claim of live IAM or managed-runtime verification."""

import asyncio
import json
from types import SimpleNamespace

import boto3
from mangum import Mangum
from moto import mock_aws

from app.main import create_app
from app.storage import DynamoStore
from tests.test_lambda import function_url_event


@mock_aws
def test_function_url_adapter_persists_counter_and_handles_deleted_table():
    db = boto3.client(
        "dynamodb",
        region_name="ap-southeast-2",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    db.create_table(
        TableName="integration-hits",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
        ProvisionedThroughput={"ReadCapacityUnits": 1, "WriteCapacityUnits": 1},
    )
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        adapter = Mangum(create_app(DynamoStore("integration-hits", db)), lifespan="off")
        for expected in [1, 2]:
            response = adapter(
                function_url_event("POST", "/hits"), SimpleNamespace(aws_request_id="integration")
            )
            assert response["statusCode"] == 200
            assert json.loads(response["body"]) == {"hits": expected}
        item = db.get_item(
            TableName="integration-hits", Key={"pk": {"S": "hits"}}, ConsistentRead=True
        )["Item"]
        assert item["hit_count"]["N"] == "2"
        db.delete_table(TableName="integration-hits")
        failure = adapter(
            function_url_event("POST", "/hits"), SimpleNamespace(aws_request_id="integration")
        )
        assert failure["statusCode"] == 503
        assert json.loads(failure["body"]) == {"detail": "Counter storage is unavailable"}
    finally:
        loop.close()
        asyncio.set_event_loop(None)
        db.close()
