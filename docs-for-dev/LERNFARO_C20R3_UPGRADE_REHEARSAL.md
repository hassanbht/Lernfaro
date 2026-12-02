# C20-R3B — accepted Product rehearsal

**BLOCKED_DOCKER_BUILD** — accepted image not yet available at the bounded
inspection. This is not a failed build assertion: both existing build clients
were alive with package-installation progress. No third build was started.

Authoritative source remains `94fc5b9a048051232fecd08f0eeb7f1187105e42` on
`product/phase-0.5-preserve-product-layer`. Accepted build client PID 22804
uses `D:\AI\release-validation\c20r3\compose\compose.yaml`, target
`lernfaro-c20r3:94fc5b9`, authoritative build context and Dockerfile production
target. Old recovery client PID 24388 owns `compose.yaml up -d --no-deps
--force-recreate deeptutor` from the obsolete deployment. Neither was canceled.
Build sessions shared package-install work; last inspected logs were making
progress. Docker daemon 29.8.0 responded normally (12 CPUs, ~14 GiB memory).
Host C: had only ~660 MiB free, a serious build risk; D: had ~106 GiB free.
No global cleanup or Docker storage changes were made.

Original Product remains container `726792c1…`, image
`sha256:9dde2c5b20a922334bfc16300cc42bfa40d069768011458bf94a8912321164cf`,
old source checkout `cfd7fae51474982a904863ec0f738f4b49fd6be7` (image itself
has no source revision attestation). Original mounts and Gateway identity remain
unchanged. No live Product upgrade is authorized.

Prepared rehearsal uses project/network `lernfaro-c20r3`, containers with that
prefix, copied data only, and loopback ports backend 4801, frontend 4802,
PocketBase 8501. Settings in the copy enable native authentication, HTTP local
cookies and CORS `http://127.0.0.1:4802`; deployment mode is development.
No rehearsal container has yet been launched and no real key was configured.

Before startup, add `REAL_UPSTREAM_DISPATCH_ALLOWED=false` to the rehearsal
environment and verify no saved real connection exists. This flag is a recorded
restriction, not proof of network-level isolation; never invoke generation.
After the existing build completes, inspect actual source files/hashes in the
image, architecture, startup commands and labels before starting with
`docker compose ... up -d --no-build`. A tag alone is not provenance.

Health, copied existing-admin authentication, browser Sub2API visibility,
synthetic connection persistence, migrations and restart acceptance are all
**NOT_TESTED**, blocked on image completion. Do not equate the old C19-R7
synthetic counts with fresh rehearsal results.

Resumption: check the exact existing build clients and their completion result
once; inspect `docker image inspect lernfaro-c20r3:94fc5b9`. If the build failed,
capture its terminal error, especially storage exhaustion, before authorizing a
retry. Never launch another build solely because a log file remains present.
