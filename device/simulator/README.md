# Task #4 — DesignSpace device simulator

A laptop-based simulator of the DesignSpace desk sensor. It **sends** realistic light, temperature and humidity readings to the MQTT broker from Task #3 and **receives** configuration and commands from the cloud side. It follows the planned ESP32 firmware behavior described in the [business context](../../BUSINESS_CONTEXT.md) and [architecture](../../docs/architecture/README.md).

Every reading carries `"simulated": true`. As the business context states, a simulator demonstrates the data flow but does not complete the hardware integration milestone.

## What the device does

```mermaid
flowchart LR
    subgraph Device["Simulated desk sensor (device-01)"]
        E[Environment model<br/>daylight, clouds, desk lamp,<br/>temperature & humidity drift] --> F[Device logic<br/>validation, LED, buffer]
    end
    F -->|telemetry every 30 s · QoS 1| B[Mosquitto broker<br/>TLS :8883]
    F -->|status online / Last Will offline · retained| B
    F -->|events: config & command acks| B
    B -->|config: profile + interval · retained| F
    B -->|commands: read_now, identify| F
    B <--> C[Cloud side<br/>cloud_console.py as 'backend']
```

| Direction | Topic (`designspace/workspaces/studio-01/devices/device-01/...`) | Content |
| --- | --- | --- |
| Device → cloud | `telemetry` | One reading per interval (default 30 s), QoS 1, not retained |
| Device → cloud | `status` | `online` after connecting, `offline` on shutdown or as the broker's Last Will after a connection loss (retained) |
| Device → cloud | `events` | `config_ack` / `command_ack` with `applied`, `accepted`, `ignored`, `duplicate` or `rejected` plus a reason |
| Cloud → device | `config` | Desired state, retained: active activity profile and reporting interval, with an increasing `config_version` |
| Cloud → device | `commands` | One-off: `read_now` (send a reading immediately), `identify` (blink the LED) |

**Simulated readings.** Daylight follows the local time of day through a window, reduced by drifting cloud cover. The designer turns a desk lamp on and off (usually on in the evening, off at night). The room is warmer in the afternoon and the lamp adds some heat. Humidity moves opposite to temperature. Values are clamped to the supported ranges of the sensors a real build would use (BH1750 light: 0–65535 lx; SHT31: −40–125 °C, 0–100 %RH).

**Receiving configuration.** The device validates the profile before using it. All three ranges are required, with min < max, light ≥ 0 and humidity within 0–100 %. The interval must be 5–3600 s, and older or repeated `config_version` values are ignored. Invalid configuration is rejected with a reason, and the previous settings stay active. Configuration is retained, so a restarted device receives its current profile as soon as it connects.

**Status LED.** With a profile active, the simulated LED is green when every measurement is in range and amber otherwise. It is off when no profile is active. This is local feedback only: the five-minute sustained-deviation alerts remain the backend's job (US-05).

**Commands.** Each command has a `command_id` and `issued_at`. QoS 1 can deliver a message twice, so repeated IDs are acknowledged as `duplicate` and not run again. Commands older than five minutes are rejected as expired.

**Connection loss.** While offline, readings are buffered (up to 2 hours at 30 s) and sent in order on reconnection, keeping their original `measured_at` time. The backend can use them to fill history gaps without treating them as current (business rules, section 8). The broker publishes the device's Last Will `offline` status when the connection drops.

Telemetry payload (Task #3 schema, plus `sequence`):

```json
{
  "reading_id": "8c06e607-1a05-4013-9f34-ea10b1dba41e",
  "device_id": "device-01",
  "workspace_id": "studio-01",
  "measured_at": "2026-11-28T15:54:19.276000+00:00",
  "sequence": 2,
  "illuminance_lux": 362.0,
  "temperature_c": 22.31,
  "humidity_percent": 42.4,
  "simulated": true
}
```

## Demo scenarios

| Scenario | What happens | Business rule shown |
| --- | --- | --- |
| `normal` | Realistic day | Live readings, 24-hour history (UC-04) |
| `dim` | After 1 min the lamp goes off and the blinds close; light stays ~70 lx | Sustained deviation → alert (UC-03, US-05) |
| `warm` | After 1 min the room heats ~0.3 °C/min up to 29 °C | Sustained deviation for temperature |
| `dropout` | After 2 min Wi-Fi is lost for 6 min, then readings are buffered and replayed | Offline after 5 min, gaps, out-of-order data (UC-05, US-07) |

## Run it

Start the Task #3 broker first ([instructions](../../infrastructure/mqtt/README.md)). The broker configuration changed in this task (new ACL rules), so restart it if it was already running:

```bash
cd infrastructure/mqtt
docker compose restart broker
```

(Use `docker-compose` if you installed the standalone executable, as in the Task #3 README.)

**Terminal 1: the device**

Since Bonus Task #10 the Compose `device` service authenticates with its **X.509 client certificate (mTLS, port 8884)** instead of a password. Run `sh security/setup.sh` once from the repository root to issue the certificate ([Task #10](../../security/README.md#2-mtls-device-certificates-on-mqtts)).

```bash
docker compose --profile tools run --build --rm device
docker compose --profile tools run --rm device --scenario dim --interval 10
```

**Terminal 2: the cloud side** (acts as the `backend` account)

```bash
docker compose --profile tools run --build --rm cloud watch
docker compose --profile tools run --rm cloud profile Sketching --light 300 750 --temp 20 24 --humidity 40 60
docker compose --profile tools run --rm cloud interval 10
docker compose --profile tools run --rm cloud read-now
docker compose --profile tools run --rm cloud identify
docker compose --profile tools run --rm cloud clear-profile
```

Each `cloud` command waits for the device's acknowledgement and prints it.

Without Docker for the clients, run them with Python 3.10+ on the host from `device/simulator`. They use the `localhost` broker address and the certificates in `infrastructure/mqtt/secrets/`:

```bash
pip install -r requirements.txt
python designspace_device.py --scenario dim                 # TLS + password on localhost:8883
python designspace_device.py --auth mtls --scenario dim     # client certificate on localhost:8884 (Task #10)
python cloud_console.py profile Sketching --light 300 750 --temp 20 24 --humidity 40 60
```

## Example session

```text
16:54:18  DesignSpace simulated sensor device-01 (workspace studio-01), scenario "dropout": ...
16:54:18  connected to broker:8883 over TLS as device-01
16:54:18  #1      359.8 lx  22.25 °C   42.6 %  LED off   sent
16:54:19  <- config v1 applied: profile='Sketching', interval=5s
16:54:19  <- command 'read_now' accepted
16:54:19  #2      362.5 lx  22.31 °C   42.4 %  LED green sent | Sketching: light ok, temp ok, humidity ok
16:54:19  <- command 'read_now' duplicate: already handled
16:54:19  SCENARIO: Wi-Fi lost (simulated). Broker will publish the Last Will "offline".
16:54:19  #3      346.8 lx  22.24 °C   41.8 %  LED green buffered (1) | Sketching: ...
16:54:20  SCENARIO: Wi-Fi restored, reconnecting
16:54:20  sending 2 buffered reading(s) recorded while offline
```

## Tests

Offline unit tests for the environment model, payload, profile/config validation, command handling and LED logic. These don't need a broker:

```bash
cd device/simulator
python -m unittest -v test_device.py
```

The Task #3 integration test also checks the new downlink and permissions. The backend command must reach the device, the device acknowledgement must reach the backend, and the device must not be able to publish commands or configuration:

```bash
cd infrastructure/mqtt
docker compose --profile tools run --build --rm client test
```

## Files

| File | Purpose |
| --- | --- |
| `designspace_device.py` | Device: MQTT connection, Last Will, buffering, config/command handling, main loop |
| `environment.py` | Sensor environment model and demo scenarios |
| `cloud_console.py` | Cloud-side tool: send config/commands, watch device messages |
| `test_device.py` | Offline unit tests |
| `Dockerfile`, `requirements.txt` | Container image used by the `device` and `cloud` Compose services |

## Path to real hardware

The same topics, payloads and acknowledgements apply to an ESP32 with a BH1750 (I2C light) and an SHT31 or BME280 (I2C temperature/humidity), using the PubSubClient or ESP-MQTT library with TLS. A physical device on the LAN also needs the broker changes listed in the Task #3 README: a network bind, a certificate with the host's LAN address, and a firewall rule.
