# Serverless Student Notes / Resource Sharing Portal

Upload PDF notes to S3 via pre-signed URLs, store metadata in DynamoDB, search and download.

```
Browser ──► S3 static website (index.html)
   │
   ├─ POST /upload-url ─► API Gateway ─► Lambda ─► pre-signed POST (S3)
   ├─ POST (file) ───────────────────────────────► S3 (direct, private bucket)
   ├─ POST /notes ──────► API Gateway ─► Lambda ─► DynamoDB (metadata)
   ├─ GET  /notes?... ──► API Gateway ─► Lambda ─► DynamoDB (query/scan)
   └─ GET  /notes/{id}/download ─► Lambda ─► pre-signed GET (S3)
```

## Deploy (AWS CLI + SAM CLI configured, free tier is enough)

```bash
sam build
sam deploy --guided          # stack name: notes-portal, accept defaults
```

Copy `ApiUrl` from the outputs, paste it into `frontend/index.html` (`const API = ...`), then host the frontend:

```bash
aws s3 mb s3://<your-unique-frontend-bucket>
aws s3 website s3://<your-unique-frontend-bucket> --index-document index.html
# Console: Bucket > Permissions > turn off "Block public access", add a public-read bucket policy
aws s3 cp frontend/index.html s3://<your-unique-frontend-bucket>/
```

Then redeploy with CORS locked to your site:
`sam deploy --parameter-overrides AllowedOrigin=http://<bucket>.s3-website-<region>.amazonaws.com`

(You may skip hosting and just open `index.html` locally while testing; keep `AllowedOrigin='*'`.)

## Run tests (no AWS account needed)

```bash
pip install boto3 "moto[s3,dynamodb]" pytest
python -m pytest tests -q
```

## Design notes
- Notes bucket is private; files are only reachable via 5-minute pre-signed URLs.
- Pre-signed **POST** enforces `application/pdf` and a 1 byte-10 MB size limit on the S3 side.
- `save_metadata` verifies the object exists in S3 before writing to DynamoDB.
- Least-privilege IAM per Lambda (SAM policy templates).
- Search: subject uses a GSI query; tag/keyword filter in Lambda (fine at mini-project scale; OpenSearch/Algolia would replace it at scale).

## Cleanup (to avoid charges)
`sam delete` and empty/delete the frontend bucket.
