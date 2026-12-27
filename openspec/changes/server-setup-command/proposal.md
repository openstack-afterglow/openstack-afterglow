# One command that adds an external server

## Why

A manager had to paste seven shell lines on the server, compare a fingerprint, run a check and add the server by hand. Packages that were missing on the server were only found later.

## What changes

- A domain manager enters the server and agrees to root access; the wizard then shows `curl -fsSL <public address>/api/v1/setup/<code> | sudo bash`.
- The script installs missing packages, prepares the management account and reports the public host keys back once. Afterglow checks, registers and reads the package information with its existing functions. The terminal and the wizard show the same stages.
- The code is random, kept as a hash in Redis, valid for 30 minutes, bound to one server and usable for one registration.
- Linking an existing instance offers the same command for its management account.
- The delivery is generic: a cleanup script needs one function and one entry.

## Out of scope

- Installing GPU drivers, restarts, updates of installed packages.
- The removal of the management account (separate change); this change only records what the script made.
