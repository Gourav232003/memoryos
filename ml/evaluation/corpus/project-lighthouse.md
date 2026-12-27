# Project Lighthouse: Kick-off Notes

Priya Raman leads the project and Tomas Berg owns the data pipeline. The aim is to cut the time support staff spend searching for answers by 30 percent before the end of the third quarter.

## Decisions

We will use PostgreSQL with the pgvector extension instead of a separate vector database, because the operations team already runs PostgreSQL. The first release covers English help articles only. German and Spanish follow once the evaluation set has been translated.

## Risks

About a fifth of the help articles are out of date, and nobody currently owns their review. The single sign-on integration depends on the security team, who cannot start before March.

## Open questions

We have not agreed how long search logs may be kept. Legal has been asked to propose a retention period.
