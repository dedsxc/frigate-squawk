# frigate-squawk

Play a sound on a Reolink camera when Frigate raises an alert.

## Architecture

```mermaid
flowchart LR
    F["Frigate<br/>(MQTT / HTTP)"] --> S["squawk<br/>(FastAPI webhook, cooldown,<br/>camera/zone filter, dry-run)"]
    S --> R["reolink_aio<br/>(Baichuan 9000)"]
    R --> C["Reolink camera<br/>(siren)"]
```
