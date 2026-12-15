# Public API startup

The installed backend exposes one command for the existing API application:

```text
python -I -B -m ai_support.api --config /absolute/startup.json
```

`--help` prints this usage without starting the server. The API workload must
select this command explicitly; the backend image's Case-worker default and
separate frontend serving are unchanged.

## Protected inputs

The startup document is a closed object, at most 8 KiB:

```json
{
  "schema_version": 1,
  "settings_file": "/run/aep/settings.json",
  "runtime_connection_file": "/run/aep/runtime-connection",
  "session_secret_file": "/run/aep/session-secret",
  "listen": {"host": "127.0.0.1", "port": 8443},
  "tls": {
    "certificate_file": "/run/aep/server.crt",
    "key_file": "/run/aep/server.key"
  }
}
```

These are illustrative references, not provisioned credentials. The operator's
existing input owners supply the files. Every reference is an absolute path
without symlink components. Files must be regular, owned by the executing user,
single-link and inaccessible to group or other users. Startup binds bytes and
file identity, then rechecks them before opening the listener.

Settings are bounded to 1 MiB and use the existing `Settings` validator. They
cannot supply `database_urls`, `session_secret` or `model_qualification_relay`.
The runtime connection is bounded to 16 KiB and must match the original
application runtime binding; migration credentials are rejected. The session
secret is exactly 32 bytes. TLS certificate and key limits are 64 KiB and 16 KiB.
The settings' Kubernetes CA, token and recovery references remain subject to
their existing owners and are also pinned before listening. Errors do not print
protected content.

## Serving and shutdown

Startup constructs the existing `create_app`, owns its real lifespan and joins
server cleanup before closing the application pool. No supplied application,
middleware, callback, role or connection can replace that composition. TLS loads
the verified bytes through anonymous descriptor-backed files, closing those
descriptors before admission or on failure. Replacing and restoring a parent
directory cannot substitute different certificate bytes during loading.

The server uses one worker, concurrency and backlog limits of 32, five-second
keepalive and a ten-second graceful-shutdown deadline. SIGINT, SIGTERM,
cancellation and server errors retain one shutdown-and-join operation, including
the startup listener handoff. Repeated cancellation cannot skip owned cleanup.
The original cancellation or error survives cleanup; failed cleanup cannot
be reported as successful completion. Arbitrary application finalizers have no
universal completion-time guarantee.

## Verification boundary

The reviewed contribution has 65 unique source checks, ten installed regression
repeats and five canonical installed-process repeats. The integration checkout
independently passes the 57 unit cases. Retained evidence covers protected-input
refusal, byte custody, real lifespan, HTTPS process behavior and cancellation
cleanup on macOS with CPython 3.12.16 and Uvicorn 0.54.0. Source fault injection
is distinguished from canonical installed-process runs.

Successful genuine installed OIDC login and authenticated current-session
behavior remain unproved. Public HTTPS issuer and protected-custody prerequisites
remain necessary; preseeded sessions or injected transports supply no credit.
This component does not qualify Linux/container deployment, Kubernetes access,
production operation or the whole product. Previous failed trials remain evidence.
