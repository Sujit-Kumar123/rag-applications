# Grounded RAG — Frontend

Next.js (App Router) UI for the Grounded RAG FastAPI backend: chat with streamed answers that are verified claim by claim, document management, a retrieval playground, evaluation dashboards and admin tooling.

## Stack

Next.js 16 (App Router, `output: "standalone"`), React 19, TypeScript (strict), Tailwind CSS v4, shadcn/ui-style components (Radix + CVA + tailwind-merge + lucide-react), TanStack Query v5, sonner, next-themes.

## Setup

```bash
cp .env.example .env.local     # set NEXT_PUBLIC_API_URL if the API is not on http://localhost:8000
npm install
npm run dev                    # http://localhost:3000
```

`NEXT_PUBLIC_API_URL` is the backend origin **without** `/api/v1`. It is inlined at build time, so rebuild after you change it. The backend must allow CORS from the frontend origin and must accept the `Authorization` and `X-Workspace-ID` headers.

## Scripts

| Script          | Purpose                                  |
| --------------- | ---------------------------------------- |
| `npm run dev`   | Dev server with hot reload               |
| `npm run build` | Production build (standalone output)     |
| `npm start`     | Serve the production build (`next start`) |
| `npm run lint`  | ESLint (next/core-web-vitals + TS)       |

## Docker

```bash
# from the repo root
docker build -f docker/frontend.Dockerfile --build-arg NEXT_PUBLIC_API_URL=http://localhost:8000 -t grounded-rag-frontend ./frontend
docker run -p 3000:3000 grounded-rag-frontend
```

Or run `docker compose --profile app up -d --build` to start the full stack.

## Structure

```
src/
  app/
    (auth)/login, (auth)/register   public auth pages
    (app)/layout.tsx                auth guard + app shell (header, workspace switcher, user menu)
    (app)/chat                      streaming chat, conversation history, verification UI
    (app)/documents                 upload (drag & drop), status table, detail sheet, reindex/delete
    (app)/search                    retrieval playground (hybrid/vector/keyword, rerank, scores)
    (app)/evaluation                metrics dashboard, datasets, runs and per-item results
    (app)/admin                     stats, users, review queue, audit log (admins only)
  components/
    ui/                             shadcn-style primitives
    chat/                           answer renderer with [S#] citation chips, source sheet, claims/sources/conflicts panels
    evaluation/, layout/, shared/
  hooks/                            React Query hooks (session, documents, chat + SSE streaming, search, evaluation, admin)
  lib/
    types.ts                        TypeScript types mirroring backend Pydantic schemas
    api.ts                          fetch client (auth/workspace headers, error normalisation, 401 → /login)
    sse.ts                          Server-Sent Events parser for fetch streams
    storage.ts                      localStorage session (JWT + selected workspace)
```

## Behaviour notes

- The JWT and the selected workspace are kept in `localStorage`. Every request sends `Authorization: Bearer …`, and workspace-scoped requests also send `X-Workspace-ID`. On a 401 the token is cleared and you are redirected to `/login`.
- Chat uses `POST /api/v1/chat/stream` through `fetch` + `ReadableStream`. `stage` events drive the pipeline progress, `token` events add to the verified answer, and `final` replaces the message with the full `RAGResponse`.
- The documents list refreshes every 3 s while any document is pending or processing. The evaluation runs list refreshes every 4 s while any run is pending or running.
- Users with the workspace role `viewer` cannot upload, delete, reindex or start evaluation runs.
