## service-status

```text
NAME                                 IMAGE                             COMMAND                  SERVICE    CREATED          STATUS                    PORTS
rooman-doc-verification-clamav-1     clamav/clamav:stable              "/init"                  clamav     21 minutes ago   Up 4 minutes (healthy)    127.0.0.1:13310->3310/tcp
rooman-doc-verification-minio-1      cgr.dev/chainguard/minio:latest   "/usr/bin/minio serv…"   minio      21 minutes ago   Up 4 minutes              127.0.0.1:19000->9000/tcp
rooman-doc-verification-postgres-1   postgres:17-alpine                "docker-entrypoint.s…"   postgres   21 minutes ago   Up 21 minutes (healthy)   127.0.0.1:15432->5432/tcp
rooman-doc-verification-rabbitmq-1   rabbitmq:4-management             "docker-entrypoint.s…"   rabbitmq   21 minutes ago   Up 21 minutes (healthy)   127.0.0.1:15673->5672/tcp
```

## service-logs

```text
clamav-1    | Mon Dec 14 08:07:42 2026 -> ELF support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> Mail files support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> OLE2 support enabled.
postgres-1  | 2026-12-14 07:50:28.971 UTC [1] LOG:  listening on IPv6 address "::", port 5432
minio-1     |        3: github.com/chainguard-forks/minio/cmd/object-api-common.go:63:cmd.newStorageAPI()
postgres-1  | 2026-12-14 07:50:28.973 UTC [1] LOG:  listening on Unix socket "/run/postgresql/.s.PGSQL.5432"
clamav-1    | Mon Dec 14 08:07:42 2026 -> PDF support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> SWF support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> HTML support enabled.
postgres-1  | 2026-12-14 07:50:28.977 UTC [57] LOG:  database system was shut down at 2026-12-14 07:50:28 UTC
postgres-1  | 2026-12-14 07:50:28.982 UTC [1] LOG:  database system is ready to accept connections
postgres-1  | 2026-12-14 07:55:28.981 UTC [55] LOG:  checkpoint starting: time
clamav-1    | Mon Dec 14 08:07:42 2026 -> XMLDOCS support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> HWP3 support enabled.
clamav-1    | Mon Dec 14 08:07:42 2026 -> OneNote support enabled.
postgres-1  | 2026-12-14 07:56:35.485 UTC [55] LOG:  checkpoint complete: wrote 647 buffers (3.9%); 1 WAL file(s) added, 0 removed, 0 recycled; write=66.415 s, sync=0.042 s, total=66.504 s; sync files=645, longest=0.001 s, average=0.001 s; distance=5368 kB, estimate=5368 kB; lsn=0/1E81530, redo lsn=0/1E80EC0
postgres-1  | 2026-12-14 08:00:28.554 UTC [55] LOG:  checkpoint starting: time
postgres-1  | 2026-12-14 08:00:33.571 UTC [55] LOG:  checkpoint complete: wrote 51 buffers (0.3%); 0 WAL file(s) added, 0 removed, 0 recycled; write=4.987 s, sync=0.014 s, total=5.018 s; sync files=48, longest=0.008 s, average=0.001 s; distance=57 kB, estimate=4837 kB; lsn=0/1E8F618, redo lsn=0/1E8F5C0
clamav-1    | Mon Dec 14 08:07:42 2026 -> Self checking every 600 seconds.
minio-1     |        2: github.com/chainguard-forks/minio/cmd/format-erasure.go:568:cmd.initStorageDisksWithErrors.func1()
minio-1     |        1: github.com/minio/pkg/v3@v3.1.3/sync/errgroup/errgroup.go:123:errgroup.(*Group).Go.func1()
minio-1     | MinIO Object Storage Server
minio-1     | Copyright: 2015-2026 MinIO, Inc.
minio-1     | License: GNU AGPLv3 - https://www.gnu.org/licenses/agpl-3.0.html
clamav-1    | Mon Dec 14 08:07:42 2026 -> Set stacksize to 1048576
clamav-1    | socket found, clamd started.
minio-1     | Version: RELEASE.2026-12-14T00-10-59Z (go1.27.5 linux/arm64)
postgres-1  | 2026-12-14 08:05:28.605 UTC [55] LOG:  checkpoint starting: time
minio-1     | 
minio-1     | API: http://172.20.0.3:9000  http://127.0.0.1:9000 
minio-1     | WebUI: http://172.20.0.3:42645 http://127.0.0.1:42645  
minio-1     | 
minio-1     | Docs: https://docs.min.io
postgres-1  | 2026-12-14 08:05:34.192 UTC [55] LOG:  checkpoint complete: wrote 57 buffers (0.3%); 0 WAL file(s) added, 0 removed, 0 recycled; write=5.579 s, sync=0.005 s, total=5.588 s; sync files=50, longest=0.001 s, average=0.001 s; distance=98 kB, estimate=4363 kB; lsn=0/1EA7F70, redo lsn=0/1EA7F18
postgres-1  | 2026-12-14 08:10:28.197 UTC [55] LOG:  checkpoint starting: time
postgres-1  | 2026-12-14 08:10:34.637 UTC [55] LOG:  checkpoint complete: wrote 63 buffers (0.4%); 0 WAL file(s) added, 0 removed, 0 recycled; write=6.418 s, sync=0.009 s, total=6.441 s; sync files=52, longest=0.003 s, average=0.001 s; distance=110 kB, estimate=3938 kB; lsn=0/1EC3788, redo lsn=0/1EC3730
rabbitmq-1  | 2026-12-14 07:54:07.374907+00:00 [info] <0.1066.0> closing AMQP connection (172.20.0.1:62402 -> 172.20.0.2:5672, vhost: '/', user: 'trust', duration: '2M, 14s')[0m
rabbitmq-1  | 2026-12-14 07:54:09.259759+00:00 [info] <0.1840.0> accepting AMQP connection 172.20.0.1:64384 -> 172.20.0.2:5672[0m
rabbitmq-1  | 2026-12-14 07:54:09.274418+00:00 [info] <0.1840.0> User 'trust' authenticated successfully[0m
rabbitmq-1  | 2026-12-14 07:54:09.282379+00:00 [info] <0.1840.0> connection 172.20.0.1:64384 -> 172.20.0.2:5672: user 'trust' authenticated and granted access to vhost '/'[0m
rabbitmq-1  | 2026-12-14 07:56:32.774637+00:00 [info] <0.1840.0> closing AMQP connection (172.20.0.1:64384 -> 172.20.0.2:5672, vhost: '/', user: 'trust', duration: '2M, 23s')[0m
rabbitmq-1  | 2026-12-14 07:56:34.513173+00:00 [info] <0.2592.0> accepting AMQP connection 172.20.0.1:55330 -> 172.20.0.2:5672[0m
rabbitmq-1  | 2026-12-14 07:56:34.515579+00:00 [info] <0.2592.0> User 'trust' authenticated successfully[0m
rabbitmq-1  | 2026-12-14 07:56:34.516796+00:00 [info] <0.2592.0> connection 172.20.0.1:55330 -> 172.20.0.2:5672: user 'trust' authenticated and granted access to vhost '/'[0m
rabbitmq-1  | 2026-12-14 08:07:09.464761+00:00 [info] <0.2592.0> closing AMQP connection (172.20.0.1:55330 -> 172.20.0.2:5672, vhost: '/', user: 'trust', duration: '10M, 34s')[0m
rabbitmq-1  | 2026-12-14 08:07:11.097785+00:00 [info] <0.5797.0> accepting AMQP connection 172.20.0.1:64828 -> 172.20.0.2:5672[0m
rabbitmq-1  | 2026-12-14 08:07:11.100292+00:00 [info] <0.5797.0> User 'trust' authenticated successfully[0m
rabbitmq-1  | 2026-12-14 08:07:11.101731+00:00 [info] <0.5797.0> connection 172.20.0.1:64828 -> 172.20.0.2:5672: user 'trust' authenticated and granted access to vhost '/'[0m
```

## API HTTP log excerpt

```text
INFO:     127.0.0.1:54412 - "POST /api/v1/documents HTTP/1.1" 503 Service Unavailable
INFO:     127.0.0.1:54457 - "GET /api/v1/documents?q=scanner-down HTTP/1.1" 200 OK
INFO:     127.0.0.1:54457 - "POST /api/v1/documents HTTP/1.1" 201 Created
INFO:     127.0.0.1:54457 - "PATCH /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1/trash HTTP/1.1" 200 OK
INFO:     127.0.0.1:54457 - "POST /api/v1/privacy/legal-holds HTTP/1.1" 201 Created
INFO:     127.0.0.1:54457 - "DELETE /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 409 Conflict
INFO:     127.0.0.1:54457 - "POST /api/v1/privacy/legal-holds/02c1ae2a-3a4e-48a8-8a3e-ebc86a0df049/release HTTP/1.1" 200 OK
INFO:     127.0.0.1:54457 - "DELETE /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 409 Conflict
INFO:     127.0.0.1:54457 - "GET /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1/retention-check HTTP/1.1" 200 OK
INFO:     127.0.0.1:54457 - "DELETE /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 409 Conflict
INFO:     127.0.0.1:54457 - "GET /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 200 OK
INFO:     127.0.0.1:54457 - "DELETE /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 204 No Content
INFO:     127.0.0.1:54457 - "GET /api/v1/documents/a9a68c1a-60f4-43fa-ba7a-5f678feab2f1 HTTP/1.1" 404 Not Found
```

## Worker log excerpt

```text
{"ts": "2026-12-14T08:07:11.132229+00:00", "level": "INFO", "logger": "trust.worker", "message": "worker started", "queues": ["trust.bootstrap", "trust.contracts", "trust.forms", "trust.documents"]}
```
