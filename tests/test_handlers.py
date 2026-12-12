import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="x",
                  AWS_SECRET_ACCESS_KEY="x", BUCKET_NAME="test-bucket",
                  TABLE_NAME="NotesTable", MAX_UPLOAD_MB="1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


@pytest.fixture
def h():
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket="test-bucket")
        boto3.client("dynamodb").create_table(
            TableName="NotesTable", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "noteId", "AttributeType": "S"},
                {"AttributeName": "subject", "AttributeType": "S"},
                {"AttributeName": "uploadedAt", "AttributeType": "N"}],
            KeySchema=[{"AttributeName": "noteId", "KeyType": "HASH"}],
            GlobalSecondaryIndexes=[{
                "IndexName": "subject-index",
                "KeySchema": [{"AttributeName": "subject", "KeyType": "HASH"},
                              {"AttributeName": "uploadedAt", "KeyType": "RANGE"}],
                "Projection": {"ProjectionType": "ALL"}}])
        import importlib
        import handlers
        importlib.reload(handlers)
        yield handlers


def ev(body=None, qs=None, path=None):
    return {"body": json.dumps(body) if body is not None else None,
            "queryStringParameters": qs, "pathParameters": path}


def upload(h, title="DBMS Unit 1", subject="dbms", tags="sql, unit1", who="Rithika"):
    r = h.get_upload_url(ev({"filename": "a.pdf"}))
    nid = json.loads(r["body"])["noteId"]
    boto3.client("s3").put_object(Bucket="test-bucket", Key=f"notes/{nid}.pdf",
                                  Body=b"%PDF-1.4 test")
    return h.save_metadata(ev({"noteId": nid, "title": title, "subject": subject,
                               "uploader": who, "tags": tags})), nid


def test_upload_url_ok(h):
    r = h.get_upload_url(ev({"filename": "notes.pdf"}))
    b = json.loads(r["body"])
    assert r["statusCode"] == 200 and "url" in b["upload"]
    assert b["key"].startswith("notes/") and b["maxBytes"] == 1048576


def test_upload_url_rejects_non_pdf(h):
    assert h.get_upload_url(ev({"filename": "virus.exe"}))["statusCode"] == 400


def test_upload_url_bad_json(h):
    assert h.get_upload_url({"body": "{oops"})["statusCode"] == 400


def test_save_and_search(h):
    r, nid = upload(h)
    assert r["statusCode"] == 201
    item = json.loads(r["body"])
    assert item["subject"] == "DBMS" and item["tags"] == ["sql", "unit1"]
    s = json.loads(h.search_notes(ev(qs={"subject": "dbms"}))["body"])
    assert s["count"] == 1 and "s3Key" not in s["notes"][0]


def test_save_requires_uploaded_file(h):
    r = h.save_metadata(ev({"noteId": "a" * 32, "title": "t", "subject": "s",
                            "uploader": "u"}))
    assert r["statusCode"] == 404


def test_save_missing_fields(h):
    r = h.save_metadata(ev({"noteId": "a" * 32, "title": "", "subject": "s",
                            "uploader": "u"}))
    assert r["statusCode"] == 400


def test_save_duplicate_rejected(h):
    _, nid = upload(h)
    with pytest.raises(Exception):
        h.save_metadata(ev({"noteId": nid, "title": "x", "subject": "s",
                            "uploader": "u"}))


def test_search_filters(h):
    upload(h, "DBMS Unit 1", "dbms", "sql")
    upload(h, "OS Scheduling", "os", "cpu,scheduling", "Friend")
    count = lambda qs: json.loads(h.search_notes(ev(qs=qs))["body"])["count"]
    assert count({}) == 2
    assert count({"subject": "os"}) == 1
    assert count({"tag": "sql"}) == 1
    assert count({"q": "friend"}) == 1
    assert count({"q": "nothing-here"}) == 0
    assert count({"subject": "dbms", "q": "scheduling"}) == 0


def test_download_and_counter(h):
    _, nid = upload(h)
    r = h.get_download_url(ev(path={"noteId": nid}))
    assert r["statusCode"] == 200
    assert "X-Amz-Signature" in json.loads(r["body"])["downloadUrl"] or \
        "Signature" in json.loads(r["body"])["downloadUrl"]
    s = json.loads(h.search_notes(ev())["body"])
    assert s["notes"][0]["downloads"] == 1


def test_download_unknown_and_invalid(h):
    assert h.get_download_url(ev(path={"noteId": "b" * 32}))["statusCode"] == 404
    assert h.get_download_url(ev(path={"noteId": "../etc"}))["statusCode"] == 400
