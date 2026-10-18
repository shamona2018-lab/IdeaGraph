# Literature-tool fixtures

Responses the paper APIs return for the query "retrieval augmented generation
hallucination", used by `tests/test_literature_tool.py`.

| File | Source | How it was made |
|---|---|---|
| `crossref.json` | api.crossref.org `/works?query.bibliographic=…&rows=3&select=…` | Recorded live on 2026-10-18 (exactly the request `tools/crossref.py` sends) |
| `openalex.json` | api.openalex.org `/works?search=…&per-page=3&select=…` | Recorded live on 2026-10-18 |
| `arxiv.xml` | export.arxiv.org `/api/query` Atom feed | Written by hand in arXiv's documented Atom format, with two real papers (the recording host could not reach arXiv) |
| `s2.json` | api.semanticscholar.org `/graph/v1/paper/search` | Written by hand in the documented response shape, with two real papers; the paperIds are placeholders |

Re-record with any HTTP client and keep the query the same; the tests only
rely on the response shape and on at least one RAG/hallucination paper being
present.
