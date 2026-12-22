# frigate-squawk

Play a sound on a remote camera when Frigate raises an alert.

## Architecture

```mermaid
flowchart LR
    F["Frigate<br/>(MQTT / HTTP)"] --> S["squawk<br/>(cooldown, filter, dry-run)"]
    S --> B["backend registry"]
    B --> R["Reolink<br/>(reolink_aio, Baichuan 9000)"]
    B -.-> T["future: TP-Link Tapo, others"]
```
