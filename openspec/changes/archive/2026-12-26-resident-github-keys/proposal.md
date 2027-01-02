# GitHub keys for resident GPU bookings, and resident instances without expiry

## Why

People who book a resident GPU instance want to sign in with the keys of their GitHub account, as `ssh-import-id-gh`
does. Resident instances are meant to stay on, but every one of them got an expiry one month after its creation: the
worker asked for no expiry, and the shared creation code reads "no expiry given" as "one calendar month".

## What changes

- A booking accepts `github_username`. Every supported public key of the account opens the booking; the form previews
  type, fingerprint and comment.
- Afterglow reads the keys, at booking and once more at the start, and installs them through its own grant. The guest
  never contacts GitHub, because keys that are added inside the guest are not a login.
- The verified set is stored in `instance_request.github`; `ssh_public_key` keeps the first key. No migration, and an
  earlier release still opens the booking with that key.
- A managed resident instance has no expiry. The default of earlier releases is recognised by its exact values, only on
  the server that the registry names, and replaced once.

## Decisions

- GitHub unavailable or rate limited at the start: the keys verified at booking are used, and the booking says so.
- Account or keys gone, or the login now belongs to another account ID: nothing is opened; the reason is shown and
  checked again every five minutes.
- Keys that change on GitHub while a booking is active: ignored until it ends. A login is neither lost nor added in the
  middle of a booking, and GitHub cannot disturb it. Ending the booking is the way to shut out a leaked key.
- A linked instance belongs to a user. It keeps the ordinary schedule, so unlinking never leaves a server without expiry.
- An expiry that an administrator set differs from the default or is attributed, and is never replaced.
- Without expiry is stored as a far date, not as missing values: a server without a schedule would be enrolled again,
  and an earlier release has to be able to read it during a rolling update.

## Out of scope

- On-demand bookings; they already accept a GitHub username through cloud-init.
- Organisation accounts and GitHub Enterprise.
