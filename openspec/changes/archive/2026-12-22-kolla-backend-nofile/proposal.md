## Goal and scope

Persist soft and hard nofile 65536 exclusively for afterglow_backend in the Afterglow Kolla role. Do not alter other services, images, application code or production. The existing role runs community.docker.docker_container, not kolla_container: use the actual module's supported ulimits parameter and omit it for other services.

## Acceptance

Deploy, reconfigure and upgrade share the start task, which passes the backend-specific limit. Document installation of the reviewed role and operator verification, including recreation risk and older deployed roles. Validate the source contract locally; production application is separately authorized.
