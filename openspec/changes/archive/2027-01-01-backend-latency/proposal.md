# Backend latency on the controller of the GPU worker

Authenticated requests took seconds on one controller while requests without authentication stayed at 6-14 ms in the same processes. The event loop was therefore not blocked by the resident checks. The time goes into the chain of Keystone reads that every request makes, and it grows with the number of requests at once. Requests of a system administrator waited for a result that is never shared and then read everything again. The host also had more runnable work than cores.

Scope: no useless waiting between administrator requests, a clock that does not read Keystone again, fewer and spread-out external checks, durations of the worker phases, and no SSH command text in the log. What is authenticated afresh does not change, except for the clock, which returns only the UTC time.

Not in scope: sharing administrator results on ordinary reads, and the placement of the worker. Both are decisions for the operator.
