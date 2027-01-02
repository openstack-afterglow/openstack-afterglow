# Resident collection stall

After a network outage of the controllers, metric collection and state changes of all external GPU servers stopped until the backend was restarted. One wait without a limit was enough: all servers were handled one after the other in one pass, and the renewed role lease kept the work with the stuck process.

Scope: limits for SSH cleanup and for each server, side-by-side checks of external servers, and a watch over the worker loop. Commands that run on servers, the role lease, the API, settings and the schema do not change.
