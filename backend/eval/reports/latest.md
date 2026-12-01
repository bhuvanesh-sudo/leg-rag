# Retrieval evaluation — cuad-test-50

50 contracts · 581 answerable questions scored · 1469 unanswerable (not scored) · run 1 · git 8260569 · 2026-12-02

## Overall

| config | recall@1 | recall@3 | recall@5 | recall@10 | MRR | nDCG@5 | chars/query |
|---|---:|---:|---:|---:|---:|---:|---:|
| bm25 | 0.375 | 0.553 | 0.643 | 0.729 | 0.555 | 0.517 | 8,391 |
| dense | 0.292 | 0.465 | 0.547 | 0.645 | 0.451 | 0.425 | 7,682 |
| hybrid_rrf | 0.373 | 0.552 | 0.627 | 0.710 | 0.547 | 0.508 | 8,169 |
| hybrid_rrf_rerank | 0.366 | 0.576 | 0.657 | 0.745 | 0.557 | 0.524 | 7,904 |
| hybrid_rrf_rerank_expand | 0.509 | 0.698 | 0.783 | 0.853 | 0.663 | 0.654 | 54,298 |

hybrid_rrf_rerank_expand results also cover the sibling pieces of each matched clause, so they return more text per question (see chars/query).

![recall@5 and MRR by config](2026-12-02-retrieval.png)

## Recall@5 by clause type

| clause type | n | bm25 | dense | hybrid_rrf | hybrid_rrf_rerank | hybrid_rrf_rerank_expand | best |
|---|---:|---:|---:|---:|---:|---:|---|
| Affiliate License-Licensee | 8 | 0.793 | 0.494 | 0.731 | 0.918 | 1.000 | hybrid_rrf_rerank_expand |
| Affiliate License-Licensor | 3 | 0.609 | 0.483 | 0.672 | 0.759 | 0.999 | hybrid_rrf_rerank_expand |
| Agreement Date | 45 | 0.533 | 0.311 | 0.422 | 0.689 | 0.756 | hybrid_rrf_rerank_expand |
| Anti-Assignment | 32 | 0.864 | 0.775 | 0.816 | 0.791 | 0.872 | hybrid_rrf_rerank_expand |
| Audit Rights | 19 | 0.858 | 0.570 | 0.679 | 0.775 | 0.805 | bm25 |
| Cap On Liability | 18 | 0.730 | 0.635 | 0.724 | 0.744 | 0.800 | hybrid_rrf_rerank_expand |
| Change Of Control | 11 | 0.863 | 0.485 | 0.904 | 0.504 | 0.789 | hybrid_rrf |
| Competitive Restriction Exception | 9 | 0.778 | 0.745 | 0.825 | 0.784 | 0.889 | hybrid_rrf_rerank_expand |
| Covenant Not To Sue | 13 | 0.476 | 0.204 | 0.360 | 0.267 | 0.500 | hybrid_rrf_rerank_expand |
| Document Name | 50 | 0.400 | 0.380 | 0.380 | 0.560 | 0.800 | hybrid_rrf_rerank_expand |
| Effective Date | 31 | 0.729 | 0.595 | 0.591 | 0.788 | 0.852 | hybrid_rrf_rerank_expand |
| Exclusivity | 16 | 0.388 | 0.489 | 0.531 | 0.500 | 0.704 | hybrid_rrf_rerank_expand |
| Expiration Date | 37 | 0.768 | 0.784 | 0.865 | 0.865 | 0.919 | hybrid_rrf_rerank_expand |
| Governing Law | 36 | 0.969 | 0.883 | 0.969 | 0.914 | 0.969 | hybrid_rrf |
| Insurance | 13 | 0.860 | 0.771 | 0.893 | 0.831 | 0.935 | hybrid_rrf_rerank_expand |
| Ip Ownership Assignment | 10 | 0.494 | 0.366 | 0.534 | 0.363 | 0.600 | hybrid_rrf_rerank_expand |
| Irrevocable Or Perpetual License | 5 | 0.852 | 0.690 | 0.690 | 0.748 | 0.800 | bm25 |
| Joint Ip Ownership | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | bm25 |
| License Grant | 25 | 0.766 | 0.508 | 0.816 | 0.771 | 0.893 | hybrid_rrf_rerank_expand |
| Liquidated Damages | 7 | 0.690 | 0.690 | 0.690 | 0.690 | 0.780 | hybrid_rrf_rerank_expand |
| Minimum Commitment | 14 | 0.694 | 0.350 | 0.564 | 0.583 | 0.733 | hybrid_rrf_rerank_expand |
| Most Favored Nation | 2 | 0.500 | 0.500 | 1.000 | 0.500 | 0.500 | hybrid_rrf |
| No-Solicit Of Customers | 4 | 0.693 | 0.622 | 0.872 | 0.535 | 0.638 | hybrid_rrf |
| No-Solicit Of Employees | 6 | 0.667 | 0.833 | 0.667 | 0.667 | 0.902 | hybrid_rrf_rerank_expand |
| Non-Compete | 12 | 0.409 | 0.645 | 0.535 | 0.525 | 0.699 | hybrid_rrf_rerank_expand |
| Non-Disparagement | 4 | 0.503 | 0.397 | 0.503 | 0.503 | 0.750 | hybrid_rrf_rerank_expand |
| Non-Transferable License | 9 | 0.818 | 0.427 | 0.722 | 0.705 | 0.847 | hybrid_rrf_rerank_expand |
| Notice Period To Terminate Renewal | 6 | 0.776 | 1.000 | 0.943 | 0.943 | 0.943 | dense |
| Parties | 50 | 0.287 | 0.329 | 0.271 | 0.423 | 0.598 | hybrid_rrf_rerank_expand |
| Post-Termination Services | 10 | 0.304 | 0.167 | 0.282 | 0.300 | 0.733 | hybrid_rrf_rerank_expand |
| Price Restrictions | 0 | – | – | – | – | – | – |
| Renewal Term | 13 | 0.964 | 0.871 | 0.964 | 0.888 | 0.923 | bm25 |
| Revenue/Profit Sharing | 15 | 0.361 | 0.267 | 0.405 | 0.176 | 0.376 | hybrid_rrf |
| Rofr/Rofo/Rofn | 8 | 0.532 | 0.547 | 0.475 | 0.478 | 0.625 | hybrid_rrf_rerank_expand |
| Source Code Escrow | 0 | – | – | – | – | – | – |
| Termination For Convenience | 15 | 0.887 | 0.835 | 0.901 | 0.901 | 0.901 | hybrid_rrf |
| Third Party Beneficiary | 2 | 0.874 | 0.583 | 0.583 | 0.709 | 0.709 | bm25 |
| Uncapped Liability | 4 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | bm25 |
| Unlimited/All-You-Can-Eat-License | 2 | 0.751 | 0.751 | 1.000 | 0.500 | 0.500 | hybrid_rrf |
| Volume Restriction | 10 | 0.278 | 0.148 | 0.148 | 0.048 | 0.331 | hybrid_rrf_rerank_expand |
| Warranty Duration | 5 | 0.800 | 0.545 | 0.800 | 0.712 | 0.712 | bm25 |

Recall@k: share of the lawyer-marked answer text covered by the top k results. MRR: 1 / rank of the first result containing any answer text. nDCG@5: rank-discounted share of the answer text found in the top 5 (1.0 only when rank 1 covers all of it). chars/query: characters of context returned per question.
