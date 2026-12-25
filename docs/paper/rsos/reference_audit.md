# Reference audit: refs_to_audit.bib (42 entries)

Audited 2026-10-25 against primary sources: Crossref DOI records (api.crossref.org), ACL Anthology, arXiv abstract pages, ICLR/ICML/NeurIPS proceedings or virtual pages, and the publisher page for C&C.

**Summary:** 42 entries. **40 OK**, **1 FIX** (minor publisher string), **0 NOT FOUND**, and 1 not checkable (author's own manuscript).
All 41 checkable works exist, and their titles, author lists, venues, years, DOIs/arXiv IDs and pages match the primary sources, with the single exception noted below.

Notes, no change required:
- gu2024interesting: arXiv v4 is dated 2026-09-24, so year = 2026 is consistent with citing v4. The key says "2024", which is cosmetic.
- si2026towards: confirmed as an ICML 2026 poster (it was also shown at an ICLR 2026 workshop). ICML is correct.
- bradley2024qdaif: the ICLR page lists "G. Schott". "Gr{\'e}gory Schott" is the full form and is fine.
- reimers2019sbert: Crossref gives pages 3980–3990, but the ACL Anthology (canonical) gives 3982–3992. The bib matches the Anthology, so keep it.
- piaggio2012: Crossref gives only the first page (2594). 2594–2604 is the published range.
- saito2023, dubois2024, mouret2015, lu2024aiscientist, yamada2025aiscientistv2, qiu2025aiideabench, zhao2025deep, ho2026soundnessbench, zhang2026budgeted, gao2025goai: these are arXiv-only (no journal ref on arXiv). Saito also appeared at the NeurIPS 2023 Instruction Workshop. Citing arXiv is acceptable.

| key | status | issue / corrected value | primary source checked |
|---|---|---|---|
| anderson2024homogenization | OK | — | https://scholarcommons.scu.edu/cseng/87 (DOI 10.1145/3635636.3656204) |
| alobed2026commons | n/a | Author's own manuscript, not checkable | — |
| baek2025researchagent | OK | — | https://aclanthology.org/2025.naacl-long.342 |
| beel2025evaluating | OK | Crossref: ACM SIGIR Forum 59(1):1–20, 2025 | https://api.crossref.org/works/10.1145/3769733.3769747 ; https://arxiv.org/abs/2502.14297 |
| bradley2024qdaif | OK | — | https://iclr.cc/virtual/2024/poster/17802 |
| gao2025goai | OK | v2 is dated 2025-08-19 | https://arxiv.org/abs/2503.08549 |
| gu2024interesting | OK | v4 is dated 2026-09-24, so year 2026 is fine | https://arxiv.org/abs/2405.17044 |
| guo2025ideabench | OK | — | https://api.crossref.org/works/10.1145/3711896.3737419 |
| ho2026soundnessbench | OK | v1 is dated 2026-05-28 | https://arxiv.org/abs/2605.30329 |
| hu2025nova | OK | — | https://aclanthology.org/2025.findings-acl.1099 |
| lee2024empirical | OK | — | https://api.crossref.org/works/10.1038/s41562-024-01953-1 |
| li2025chain | OK | — | https://aclanthology.org/2025.findings-emnlp.477 |
| lu2024aiscientist | OK | — | https://arxiv.org/abs/2408.06292 |
| meincke2025chatgpt | OK | — | https://api.crossref.org/works/10.1038/s41562-025-02173-x |
| mohammadi2026experiments | OK | — | https://aclanthology.org/2026.acl-short.50 |
| padmakumar2024does | OK | — | https://proceedings.iclr.cc/paper_files/paper/2024/hash/02dec8877fb7c6aa9a79f81661baca7c-Abstract-Conference.html |
| qiu2025aiideabench | OK | — | https://arxiv.org/abs/2504.14191 |
| ruan2026evaluating | OK | Vol 17, art. 3625, 2026 | https://api.crossref.org/works/10.1038/s41467-026-70245-1 |
| schopf2026novel | FIX | publisher: `ELRA Language Resource Association` → `European Language Resources Association (ELRA)`. Optional: Crossref gives the event location as "Palma, Mallorca, Spain". The title, authors, pages 4716–4727, year and DOI are all correct. | https://api.crossref.org/works/10.63317/4c3gy3f7epnj |
| si2026gap | OK | ICLR 2026 poster | https://www.iclr.cc/virtual/2026/poster/10010564 |
| si2025can | OK | — | https://iclr.cc/virtual/2025/poster/29961 |
| si2026towards | OK | ICML 2026 poster | https://icml.cc/virtual/2026/poster/62178 ; https://arxiv.org/abs/2601.14525 |
| wang2024scimon | OK | — | https://aclanthology.org/2024.acl-long.18.bib |
| yamada2025aiscientistv2 | OK | — | https://arxiv.org/abs/2504.08066 |
| zhang2026budgeted | OK | Single author, Micah Zhang | https://arxiv.org/abs/2607.14118 |
| zhao2025deep | OK | — | https://arxiv.org/abs/2511.02238 |
| zheng2023judging | OK | D&B track, pp. 46595–46623 | https://proceedings.neurips.cc/paper_files/paper/2023/hash/91f18a1287b398d378ef22505bf41832-Abstract.html ; https://api.crossref.org/works/10.52202/075280-2020 |
| panickssery2024llm | OK | Main conference (oral) | https://api.crossref.org/works/10.52202/079017-2197 ; https://papers.nips.cc/paper_files/paper/2024/hash/7f1f0218e45f5414c79c0679633e47bc-Abstract-Conference.html |
| li2026preference | OK | — | https://proceedings.iclr.cc/paper_files/paper/2026/hash/6297baf3f5c98146b62dd3a1bffe068e-Abstract-Conference.html |
| feuer2025style | OK | — | https://proceedings.iclr.cc/paper_files/paper/2025/hash/1eb36d07ebb13be16ddbda679a95018b-Abstract-Conference.html |
| gottweis2026accelerating | OK | 51 authors; the first 10 match, so "and others" is fine | https://api.crossref.org/works/10.1038/s41586-026-10644-y |
| lu2026endtoend | OK | — | https://api.crossref.org/works/10.1038/s41586-026-10265-5 |
| mouret2015 | OK | — | https://arxiv.org/abs/1504.04909 |
| reimers2019sbert | OK | Pages match the ACL Anthology (3982–3992) | https://aclanthology.org/D19-1410.bib |
| blondel2008louvain | OK | — | https://api.crossref.org/works/10.1088/1742-5468/2008/10/P10008 |
| mcgraw1996 | OK | — | https://api.crossref.org/works/10.1037/1082-989X.1.1.30 |
| piaggio2012 | OK | — | https://api.crossref.org/works/10.1001/jama.2012.87802 |
| dubois2024 | OK | — | https://arxiv.org/abs/2404.04475 |
| saito2023 | OK | — | https://arxiv.org/abs/2310.10076 |
| chen2024drift | OK | HDSR 6(2), 2024 | https://api.crossref.org/works/10.1162/99608f92.5317da47 |
| reuel2024betterbench | OK | D&B track confirmed | https://api.crossref.org/works/10.52202/079017-0685 ; https://proceedings.neurips.cc/paper_files/paper/2024/hash/26889e8359e7ef8a7f5d77457364ca55-Abstract.html |
| wang2020minilm | OK | — | https://papers.nips.cc/paper/2020/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html |
