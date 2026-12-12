# Serverless Student Notes / Resource Sharing Portal

A lightweight serverless web app for sharing student PDF notes. Files upload directly from the browser to a private S3 bucket via pre-signed POST URLs, metadata is indexed in DynamoDB, and notes can be searched by subject, tag, or keyword and downloaded in one click.

## Architecture

```text
Browser ──► S3 static website (frontend/index.html)
   │
   ├─ POST /upload-url            ─► API Gateway ─► Lambda ─► pre-signed POST (S3)
   ├─ POST (PDF file)             ──────────────────────────► S3 (direct, private bucket)
   ├─ POST /notes                 ─► API Gateway ─► Lambda ─► DynamoDB (metadata)
   ├─ GET  /notes?subject=&tag=&q=─► API Gateway ─► Lambda ─► DynamoDB (GSI query / scan)
   └─ GET  /notes/{noteId}/download► API Gateway ─► Lambda ─► pre-signed GET (S3)
```

## Features

- **Direct-to-S3 PDF uploads** using 5-minute pre-signed POST URLs (enforces `application/pdf` and a 1 byte–10 MB size limit by default).
- **Search & filtering** by `subject` (via DynamoDB GSI `subject-index`), `tag` (clickable tag chips in the UI), and keyword `q` across title, subject, uploader, and tags.
- **Download tracking** that atomically increments a note's `downloads` counter and serves a pre-signed GET URL with a sanitized `Content-Disposition: attachment` filename.
- **Zero-build frontend** in a single HTML file (`frontend/index.html`) with automatic light/dark mode support.

## Project Structure

```text
.
├── template.yaml           # AWS SAM template (HTTP API, 4 Lambdas, S3 bucket, DynamoDB table)
├── backend/
│   └── handlers.py         # Python 3.12 Lambda handlers
├── frontend/
│   └── index.html          # Single-page vanilla HTML/CSS/JS client
└── tests/
    └── test_handlers.py    # Unit tests using moto (no AWS account required)
```

## API Endpoints

| Method & Path | Handler | Description |
| --- | --- | --- |
| `POST /upload-url` | `get_upload_url` | Accepts `{"filename": "notes.pdf"}`; returns `noteId`, `key`, `upload` (pre-signed POST `url` & `fields`), and `maxBytes`. |
| `POST /notes` | `save_metadata` | Accepts `noteId`, `title`, `subject`, `uploader`, and optional `tags` (array or comma-separated string); verifies the PDF exists in S3 before saving to DynamoDB. |
| `GET /notes` | `search_notes` | Optional query parameters: `subject`, `tag`, `q`. Returns `{"count": N, "notes": [...]}` sorted newest first. |
| `GET /notes/{noteId}/download` | `get_download_url` | Increments `downloads` in DynamoDB and returns `{"downloadUrl": "...", "expiresIn": 300}`. |

## Prerequisites

- [AWS CLI](https://aws.amazon.com/cli/) configured with credentials
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
- Python 3.12 (matches the Lambda runtime in `template.yaml`)

## Deploy to AWS

1. Build and deploy the backend stack:

   ```bash
   sam build
   sam deploy --guided          # stack name: notes-portal, accept defaults
   ```

2. Copy `ApiUrl` from the CloudFormation stack outputs and paste it into `frontend/index.html`:

   ```js
   const API = "https://<api-id>.execute-api.<region>.amazonaws.com";
   ```

3. Host `frontend/index.html` on S3 (or open it locally while testing with `AllowedOrigin='*'`):

   ```bash
   aws s3 mb s3://<your-unique-frontend-bucket>
   aws s3 website s3://<your-unique-frontend-bucket> --index-document index.html
   # In AWS Console: Bucket > Permissions > turn off "Block public access" and add a public-read bucket policy
   aws s3 cp frontend/index.html s3://<your-unique-frontend-bucket>/
   ```

4. Lock CORS on the backend API and notes bucket to your frontend origin:

   ```bash
   sam deploy --parameter-overrides AllowedOrigin=http://<your-unique-frontend-bucket>.s3-website-<region>.amazonaws.com
   ```

## Run Tests Locally

All handler tests mock S3 and DynamoDB with `moto`, so no AWS account or credentials are needed:

```bash
pip install boto3 "moto[s3,dynamodb]" pytest
python3 -m pytest tests -q
```

## Design & Security Notes

- **Private, encrypted storage:** `NotesBucket` blocks all public access, uses AES-256 server-side encryption, and exposes objects only via 5-minute (`300` s) pre-signed URLs.
- **Upload validation:** Pre-signed POST policies enforce `Content-Type: application/pdf` and `content-length-range` (`1` byte to `MAX_UPLOAD_MB`, default `10` MB).
- **Consistent metadata:** `save_metadata` checks `s3.head_object` before writing to DynamoDB (`ConditionExpression="attribute_not_exists(noteId)"`), uppercases `subject`, normalizes up to 10 lowercase `tags`, and strips internal fields (`s3Key`, `searchText`) from responses.
- **Least-privilege IAM:** Each Lambda function receives only the SAM policy templates required for its role.
- **Search behavior:** Filtering by `subject` queries the `subject-index` GSI; `tag` and keyword (`q`) filtering happen in Lambda (well-suited for small/medium collections; swap in OpenSearch or Algolia for full-text search at scale).

## Cleanup

Delete the SAM stack and remove the separate frontend S3 bucket to avoid ongoing charges:

```bash
sam delete
aws s3 rb s3://<your-unique-frontend-bucket> --force
```
