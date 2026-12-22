# frigate-squawk

Squawk: a small webhook service that turns a Frigate alert into a sound played on a remote Reolink camera.

## Status

Early stage. v1 is planned, no code yet.

## Features

v1 (planned):

- Receive Frigate alerts (MQTT or HTTP webhook)

- Trigger the camera built-in siren via reolink_aio (`set_siren`, Baichuan port 9000)

- Cooldown to avoid repeated sirens

- Per-camera and per-zone filter

- Dry-run mode (log only, no sound)

v2 (roadmap):

- Custom message instead of the siren (TTS or audio file)

## Architecture

```
+------------------+
| Frigate          |
| (MQTT / HTTP)    |
+--------+---------+
         |
         v
+------------------------------+
| squawk                       |
| - FastAPI webhook            |
| - cooldown                   |
| - camera / zone filter       |
| - dry-run                    |
+--------+---------------------+
         |
         v
+------------------------------+
| reolink_aio                  |
| (Baichuan, port 9000)        |
+--------+---------------------+
         |
         v
+------------------+
| Reolink camera   |
| (siren / sound)  |
+------------------+
```

## License

MIT
