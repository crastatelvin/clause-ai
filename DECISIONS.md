# Architecture Decisions — CLAUSE AI

## Author: Telvin Crasta | SPDX-License-Identifier: MIT

## Why two-layer analysis (regex + AI)?
Regex patterns catch specific legal red flags instantly with zero latency.
Gemini AI provides contextual reasoning and nuanced analysis regex cannot.
Two layers = speed + intelligence combined.

## Why PyMuPDF over pdfplumber?
PyMuPDF (fitz) is 3x faster, handles more PDF formats, and extracts cleaner text.
Critical for large legal documents that may be 50+ pages.

## Why IBM Plex Serif + DM Mono?
IBM Plex Serif signals legal/academic authority — it's what law firms and
publishers use. DM Mono provides technical precision for annotations and
metadata. The combination says "serious tool" without being sterile.

## Why cream/ivory theme over dark?
Legal documents are read on paper. A light, paper-like interface feels
appropriate for the domain and differentiates strongly from dark dashboards.
Each project has a distinct visual identity.

## Why MIT?
Permissive and embeddable: other tools and agents can reuse ClauseAI without a
non-commercial restriction, while the copyright notice and attribution stay with
every copy. CC BY-NC 4.0 blocked the skill/tool integration this project is
built for, so the repository is standardized on MIT.

## Why FastAPI over Flask/Express?
FastAPI gives automatic OpenAPI docs, built-in async, WebSocket support,
and Pydantic validation — all critical for a real-time AI document pipeline.

## Why WebSockets for progress?
Contract analysis takes 5-15 seconds. Real-time progress updates prevent
users from thinking the app is broken. WebSockets are the cleanest solution.
