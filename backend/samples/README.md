# Sample contracts

Four real commercial contracts used by the hand-written evaluation questions in
`eval/datasets/qa_set.json`, and handy for trying the app:

| File | Contract |
|---|---|
| `supply_agreement.pdf` | ODM supply agreement, Organic Preparations Inc. and Agape ATP International Holding (2018) |
| `web_hosting_agreement.pdf` | Website hosting agreement, i-on interactive and Centrack International (1999) |
| `master_services_agreement.pdf` | Master services agreement, RadialSpark LLC and Clear Capital (2018) |
| `non_compete_agreement.pdf` | Non-competition and non-solicitation agreement, Quaker Chemical and Gulf Oil companies (2019) |

They are exhibits to public SEC EDGAR filings, taken from the text of
[CUAD v1](https://www.atticusprojectai.org/cuad) (The Atticus Project, CC BY 4.0) and rendered to
PDF by `python -m eval.datasets.make_samples`. None of them is in the 50-contract retrieval
evaluation subset.
