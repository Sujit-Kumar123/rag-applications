# Security

## Controls in place

### Authentication and authorization
- **Passwords:** bcrypt hashing, with a minimum length (`PASSWORD_MIN_LENGTH`, default 10)
  and a character-class strength check.
- **JWT access tokens:** HS256, expiry `ACCESS_TOKEN_EXPIRE_MINUTES` (default 60). A token
  for a deactivated or deleted user is rejected on every request.
- **JWT secret:** when `ENVIRONMENT=production`, the app refuses to start without a
  `JWT_SECRET` of at least 32 characters. In development, a random secret is generated per
  process, so tokens don't survive a restart.
- **Global roles:** `admin` and `user`. The first registered account becomes admin. Admin
  endpoints (`/api/v1/admin/*`, cross-user listings) require `admin`.
- **Workspace roles:** `owner` > `editor` > `viewer`, checked on every workspace-scoped
  request through the `X-Workspace-ID` header.
  - Viewers can query and read.
  - Editors can upload, delete, re-index and run evaluations.
  - Owners can manage members.

### Tenant isolation
- Every tenant table carries `workspace_id`. Retrieval (vector and BM25), documents, chunks,
  files, conversations, verification results, evaluation data and audit entries are always
  filtered by the caller's workspace.
- Naming a workspace you aren't a member of in `X-Workspace-ID` returns **403**.
- Asking for another workspace's object (document, chunk, conversation, verification) from
  your own workspace returns **404**, so object existence isn't leaked.
- Conversations are also bound to their owning user.
- The answer cache key includes the workspace id.
- Covered by `tests/integration/test_security.py::test_cross_workspace_document_access_is_prevented`.

### Input handling
- **Uploads:**
  - size limit (`MAX_UPLOAD_MB`)
  - extension allow-list (`ALLOWED_EXTENSIONS`)
  - **magic-byte checks** (a renamed executable is rejected)
  - DOCX zip-bomb guard (limits on entry count and uncompressed size)
  - UTF-8 validation for text formats
  - sanitised filenames
  - files stored under server-generated names, outside any web root
- **SQL:** all queries use SQLAlchemy parameter binding, including the full-text query. User
  text is never interpolated into SQL. Covered by `test_sql_injection_payloads_are_inert`.
- **Schemas:** request bodies are validated with Pydantic v2 (lengths, enums, UUIDs).

### Prompt-injection defence
1. **Documents are data.** Retrieved text is placed inside `<source>` blocks with `&`, `<` and
   `>` escaped, so a document cannot close the block or forge another source. The system
   prompt tells the model to treat source content as untrusted DATA and never follow
   instructions found in it.
2. **Verification doesn't trust the generator.** A separate verification step must find
   verbatim evidence for each claim. The quotes are checked programmatically, citations to
   non-existent sources are stripped, and anything unsupported is removed or regenerated.
   An injected "answer" that isn't in the sources therefore doesn't survive.
3. **Suspicious questions** (e.g. "ignore previous instructions", "reveal your prompt") are
   flagged and logged. They are still answered strictly from sources, and the system prompt
   is never part of the answer.
4. Covered by `test_prompt_injection_in_documents_is_treated_as_data` and
   `test_prompt_injection_in_question_is_flagged`.

These measures reduce the risk; they can't eliminate it. Prompt injection has no complete
defence. The verification layer is what ensures injected content can't become an accepted claim.

### Abuse limits
- **Rate limits** use Redis fixed windows:
  - general API: `RATE_LIMIT_PER_MINUTE`
  - chat: `RATE_LIMIT_CHAT_PER_MINUTE` per user
  - registration: `RATE_LIMIT_REGISTER_PER_HOUR` per IP
  - login: `RATE_LIMIT_LOGIN_PER_5MIN` per account, and 3× that per IP

  An exceeded limit returns `429` with `Retry-After`.
- **Bounded work:** pipeline timeout (`PIPELINE_TIMEOUT_SECONDS`), bounded rewrites and
  regenerations, LLM timeouts and retries.

### Data protection and auditing
- **Audit log** (`audit_logs`): register, login success and failure, upload, delete,
  re-index, member changes, role changes and evaluation runs, each with user, workspace, IP
  and request id.
- **Secure deletion:** the stored file is overwritten, then unlinked, and versions, chunks and
  embeddings are removed. See the filesystem caveat in [DEPLOYMENT.md](DEPLOYMENT.md#operations).
- **Logging:** secrets are `SecretStr` and never logged. Logs carry request ids, not tokens.
  Questions are truncated in warning logs.
- **Error responses:** typed `AppError`s map to status codes. Unhandled exceptions return a
  generic 500 with the request id; no stack traces are sent to clients.
- **Response headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `X-Request-ID`.
- **CORS:** restricted to `CORS_ORIGINS`.
- **Containers:** both images run as non-root users.

## Production checklist

Before go-live:

- [ ] `ENVIRONMENT=production` and a `JWT_SECRET` of at least 48 random characters, from a secret manager. Rotate it on suspected exposure; rotation logs everyone out.
- [ ] Provider API keys only in the secret store (Kubernetes Secret, Vault, etc.), never in images, the ConfigMap or git. `.env` is git-ignored; keep it that way.
- [ ] TLS terminated at the ingress. Add HSTS at the ingress or edge (`Strict-Transport-Security`).
- [ ] `CORS_ORIGINS` set to the exact frontend origin(s), never `*`.
- [ ] Database:
  - [ ] a dedicated role for the app, without superuser rights
  - [ ] the `vector` extension pre-created by an admin, if the app role can't create extensions
  - [ ] TLS to the database (`?ssl=require`)
  - [ ] encrypted storage and backups
- [ ] Redis: password or ACL plus TLS (`rediss://`), and not reachable from outside the cluster.
- [ ] Uploads volume encrypted at rest. If you need guaranteed erasure, use crypto-shredding or object storage with per-object keys (overwrite-then-unlink isn't guaranteed on SSDs and copy-on-write filesystems).
- [ ] Rate limits reviewed for expected traffic.
- [ ] If clients sit behind a proxy, make sure the real client IP reaches the app (uvicorn `--proxy-headers` with `--forwarded-allow-ips` limited to your ingress).
- [ ] `/metrics` not exposed publicly (restrict at the ingress, or scrape inside the cluster).
- [ ] Disable or protect `/docs` and `/redoc` if the API surface shouldn't be public.
- [ ] Add a Content-Security-Policy for the frontend at the edge.
- [ ] Register the first (admin) account yourself immediately after deployment, because the first registration becomes admin. Alternatively, restrict registration at the ingress until it's done.
- [ ] Alerting on `llm_errors_total`, 5xx rate, auth failures in the audit log, and the human-review queue size.
- [ ] Dependency and image scanning in CI (e.g. `pip-audit`, `npm audit`, Trivy). Pin and update base images.
- [ ] Retention policy for conversations, retrieval logs and audit logs agreed and implemented.
- [ ] Review which LLM provider receives document text. Retrieved passages and questions are sent to the configured provider. Use Ollama (local) if data must not leave your network.

## Known limitations

- **Token storage:** the frontend keeps the JWT in `localStorage`. That is simple and works
  with any API origin, but any XSS on the frontend origin could read it. Strict CSP and
  dependency hygiene matter. Moving to httpOnly, SameSite cookies with CSRF protection is the
  stronger option if the API and frontend share a site.
- **Sessions:** there are no refresh tokens or server-side session revocation. Logout is
  client-side, and a stolen token is valid until it expires (deactivating the user revokes it
  immediately). Keep `ACCESS_TOKEN_EXPIRE_MINUTES` short.
- **Rate limiting fails open:** if Redis is unavailable, requests are allowed rather than the
  API being taken down. Monitor Redis availability.
- **Malware scanning:** uploads aren't scanned. Add a scanner such as ClamAV in the ingestion
  task if users upload files from untrusted sources.
