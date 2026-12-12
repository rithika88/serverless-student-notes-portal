"""Serverless Student Notes Portal - Lambda handlers.

Routes (API Gateway HTTP API):
  POST /upload-url              -> get_upload_url   (pre-signed S3 POST)
  POST /notes                   -> save_metadata    (store metadata in DynamoDB)
  GET  /notes                   -> search_notes     (list / search)
  GET  /notes/{noteId}/download -> get_download_url (pre-signed S3 GET)
"""
import json
import os
import re
import time
import uuid
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

BUCKET = os.environ.get("BUCKET_NAME", "notes-bucket")
TABLE = os.environ.get("TABLE_NAME", "NotesTable")
MAX_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "10")) * 1024 * 1024
URL_EXPIRY = 300  # seconds

s3 = boto3.client("s3")
ddb = boto3.resource("dynamodb")


def _table():
    return ddb.Table(TABLE)


def _resp(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_json_default),
    }


def _json_default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError


def _body(event):
    try:
        return json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return None


def _clean(text, limit):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


# ---------------------------------------------------------------- upload url
def get_upload_url(event, context=None):
    body = _body(event)
    if body is None:
        return _resp(400, {"error": "Invalid JSON"})
    filename = _clean(body.get("filename"), 150)
    if not filename.lower().endswith(".pdf"):
        return _resp(400, {"error": "Only PDF files are allowed"})

    note_id = uuid.uuid4().hex
    key = f"notes/{note_id}.pdf"
    post = s3.generate_presigned_post(
        Bucket=BUCKET,
        Key=key,
        Fields={"Content-Type": "application/pdf"},
        Conditions=[
            {"Content-Type": "application/pdf"},
            ["content-length-range", 1, MAX_BYTES],
        ],
        ExpiresIn=URL_EXPIRY,
    )
    return _resp(200, {"noteId": note_id, "key": key, "upload": post,
                       "maxBytes": MAX_BYTES})


# ------------------------------------------------------------ save metadata
def save_metadata(event, context=None):
    body = _body(event)
    if body is None:
        return _resp(400, {"error": "Invalid JSON"})

    note_id = _clean(body.get("noteId"), 64)
    title = _clean(body.get("title"), 120)
    subject = _clean(body.get("subject"), 60).upper()
    uploader = _clean(body.get("uploader"), 60)
    tags = body.get("tags") or []
    if isinstance(tags, str):
        tags = tags.split(",")
    tags = sorted({_clean(t, 30).lower() for t in tags if _clean(t, 30)})[:10]

    if not re.fullmatch(r"[0-9a-f]{32}", note_id):
        return _resp(400, {"error": "Invalid noteId"})
    if not (title and subject and uploader):
        return _resp(400, {"error": "title, subject and uploader are required"})

    key = f"notes/{note_id}.pdf"
    try:  # make sure the file was really uploaded
        head = s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError:
        return _resp(404, {"error": "File not found in S3. Upload it first."})

    item = {
        "noteId": note_id,
        "title": title,
        "subject": subject,
        "uploader": uploader,
        "tags": tags,
        "s3Key": key,
        "sizeBytes": head["ContentLength"],
        "uploadedAt": int(time.time()),
        "downloads": 0,
        # lower-case text used for keyword search
        "searchText": " ".join([title, subject, uploader] + tags).lower(),
    }
    _table().put_item(Item=item,
                      ConditionExpression="attribute_not_exists(noteId)")
    return _resp(201, {k: v for k, v in item.items() if k != "searchText"})


# ------------------------------------------------------------------- search
def search_notes(event, context=None):
    qs = event.get("queryStringParameters") or {}
    subject = _clean(qs.get("subject"), 60).upper()
    tag = _clean(qs.get("tag"), 30).lower()
    q = _clean(qs.get("q"), 80).lower()

    table = _table()
    items = []
    if subject:  # fast path: query the subject GSI
        kwargs = {"IndexName": "subject-index",
                  "KeyConditionExpression": "subject = :s",
                  "ExpressionAttributeValues": {":s": subject},
                  "ScanIndexForward": False}
        while True:
            r = table.query(**kwargs)
            items += r["Items"]
            if "LastEvaluatedKey" not in r:
                break
            kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    else:
        kwargs = {}
        while True:
            r = table.scan(**kwargs)
            items += r["Items"]
            if "LastEvaluatedKey" not in r:
                break
            kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    if tag:
        items = [i for i in items if tag in i.get("tags", [])]
    if q:
        items = [i for i in items if q in i.get("searchText", "")]

    items.sort(key=lambda i: i["uploadedAt"], reverse=True)
    for i in items:
        i.pop("searchText", None)
        i.pop("s3Key", None)
    return _resp(200, {"count": len(items), "notes": items})


# ----------------------------------------------------------------- download
def get_download_url(event, context=None):
    note_id = (event.get("pathParameters") or {}).get("noteId", "")
    if not re.fullmatch(r"[0-9a-f]{32}", note_id):
        return _resp(400, {"error": "Invalid noteId"})

    r = _table().get_item(Key={"noteId": note_id})
    item = r.get("Item")
    if not item:
        return _resp(404, {"error": "Note not found"})

    _table().update_item(
        Key={"noteId": note_id},
        UpdateExpression="ADD downloads :one",
        ExpressionAttributeValues={":one": 1},
    )
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", item["title"]) + ".pdf"
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": item["s3Key"],
                "ResponseContentDisposition": f'attachment; filename="{safe_name}"'},
        ExpiresIn=URL_EXPIRY,
    )
    return _resp(200, {"downloadUrl": url, "expiresIn": URL_EXPIRY})
