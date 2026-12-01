# AIO Field Bridge

A compact Modbus TCP client with a Rich terminal monitor and a local FastAPI control page. The terminal and browser share one async client and one state object. Live cards can write configured coils and holding registers; register inputs accept scaled values and encode them using the point's data type and byte/word order.

## Architecture

The bridge polls the PLC over Modbus TCP and exposes point values to other applications through its HTTP API. API writes are sent back to configured coils or holding registers.

![AIO Field Bridge architecture: PLC polling and API read/write flow](docs/images/architecture.svg)

## Screenshots

### Web interface

![AIO Field Bridge web interface](docs/images/web-ui.png)

### Terminal monitor

![AIO Field Bridge terminal monitor](docs/images/terminal.png)

## Install

Requires Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

The app targets PyModbus 3.12 or newer within the 3.x series. It calls the current `AsyncModbusTcpClient` API, including the `device_id` request argument; the read wrapper also detects older 3.x argument names when present. For decoding, it uses PyModbus's `convert_from_registers` helper when available and falls back to `struct` for unsupported APIs or little-endian bytes.

## Run the simulator and client

In one terminal:

```bash
.venv/bin/python simulator.py
```

It serves changing sample values at `127.0.0.1:5020`, device ID 1. In another terminal:

```bash
.venv/bin/python -m modbus_client --host 127.0.0.1 --port 5020
```

### Start the web app for your field device

From the project directory, run:

```bash
.venv/bin/python -m modbus_client --host YOUR_DEVICE_IP --port 502
```

To run the live terminal monitor without starting another web server:

```bash
.venv/bin/python -m modbus_client --host YOUR_DEVICE_IP --port 502 --no-web
```

Replace `YOUR_DEVICE_IP` with your field device's IP address. Press `Ctrl+C` to stop the process. Change the port if your field device uses a different one.

Open [http://localhost:8080](http://localhost:8080) to edit connection settings and the register map. By default, the web server binds localhost and every available private IPv4 address as separate sockets, without using a wildcard bind. Another computer on the same LAN can open `http://<this-computer-LAN-IP>:8080`. To limit binding to localhost, use `--web-host 127.0.0.1`; to choose explicit interfaces, pass comma-separated IPs such as `--web-host 127.0.0.1,LAN_IP` (replace `LAN_IP` with the interface address). You can run only the terminal monitor with `--no-web`, select another config file with `--config path/to/config.json`, or change the web port with `--web-port 8090`.

The web control API has no authentication. Keep it on a trusted private network and do not expose port 8080 to the public internet: reachable devices can change config, connect/disconnect, and write configured holding registers and coils.

Without `--host`, the app loads or creates `config.json` and starts disconnected. Use the page's Connect button. A supplied `--host` overrides the configured host and connects automatically on startup.

## Configuration

The config is created with sensible defaults the first time it is loaded. A point's `count` must be one for 16-bit values and booleans, and two for 32-bit values. Coils and discrete inputs use `bool`; holding and input registers use the integer or float data types.

```json
{
  "host": "127.0.0.1",
  "port": 5020,
  "device_id": 1,
  "timeout": 2.0,
  "retries": 2,
  "poll_interval_ms": 1000,
  "points": [
    {
      "name": "Temperature",
      "register_type": "holding register",
      "address": 0,
      "count": 1,
      "data_type": "int16",
      "byte_order": "big",
      "word_order": "big",
      "scale": 0.1,
      "unit": "°C"
    }
  ]
}
```

## Web page and API

The one-page UI provides a connection status pill, validated connection form, editable register table, and live value cards. Holding-register cards accept scaled numeric writes; coil cards toggle their boolean value. It refreshes `/api/status` and `/api/data` every second. The app also exposes `GET/PUT /api/config`, `POST /api/connect`, `POST /api/disconnect`, `POST /api/write`, and `/ws` (status and latest values once per second). Modbus failures are shown per point, and transport failures reconnect with exponential backoff capped at 30 seconds.

The examples below use `http://localhost:8080`. From another computer on the LAN, replace `localhost` with the bridge computer's LAN IP.

### Read point values

```bash
curl http://localhost:8080/api/data
```

The response contains one entry per configured point, including its current `value`, raw Modbus value, unit, status, and update time:

```json
{
  "data": [
    {
      "name": "Temperature",
      "register_type": "holding register",
      "address": 0,
      "data_type": "int16",
      "raw": 235,
      "value": 23.5,
      "unit": "°C",
      "status": "OK",
      "error": null,
      "updated_at": "2026-12-01T08:00:00+00:00"
    }
  ]
}
```

### Write a holding register

Use the configured point's name. The value is in the point's scaled/displayed units; the app converts it to raw Modbus register data.

```bash
curl -X POST http://localhost:8080/api/write -H 'Content-Type: application/json' -d '{"point_name":"Temperature","value":23.5}'
```

### Write a coil

Coil values must be JSON booleans (`true` or `false`):

```bash
curl -X POST http://localhost:8080/api/write -H 'Content-Type: application/json' -d '{"point_name":"Pump running","value":true}'
```

Both write requests return the point name, register type, address, written value, and a status message. Use point names and values from your register map; writes are sent to the connected field device.

## Tests

```bash
python -m pytest
```

## License

This project is licensed under the [MIT License](LICENSE).
