# Database Indexes in PostgreSQL

An index is a separate structure that lets the database find rows without reading the whole table. Every index speeds up some reads and slows down writes, because it must be updated on each insert.

## Index types

The B-tree is the default index type. It keeps keys sorted and supports equality and range queries. A hash index supports only equality comparisons. A GIN index maps each element to the rows that contain it, which suits full-text search, arrays and JSON documents. BRIN indexes store the minimum and maximum value for each block range and are tiny, but they help only when the physical order of rows follows the column.

## Using indexes well

A multicolumn B-tree index is most effective when the query filters on its leading columns. A covering index includes extra columns so that a query can be answered from the index alone. A partial index covers only the rows that satisfy a condition.

EXPLAIN ANALYZE runs a query and shows the plan the database chose with real timings. A sequential scan is not always a mistake: for small tables, or when most rows match, it is the fastest option.
