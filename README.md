# Anchor Tracker - Multi-Anchor Tag Tracking System

## Quickstart

1. **Edit anchors.yml** to set the real anchor IPs if they differ from defaults.

2. **Build & run** (on host 172.16.1.241):
   ```bash
   docker-compose build
   docker-compose up -d
   ```

3. **Configure the anchors** to send UDP to 172.16.1.241:5555 and enable tag reporting.
   Use `tera_term_commands.txt` as a reference for anchor CLI commands.

4. **Access dashboard**: http://172.16.1.241:8000/

5. **Test with a fake tag**:
   ```bash
   echo -n "TAG:TEST123" | nc -u 172.16.1.241 5555
   ```

6. **Capture raw packet** for parser tuning:
   ```bash
   sudo tcpdump -s 0 -A -n udp and port 5555 -c 1
   ```

## Build & Run Commands (Copy-Paste)

```bash
# Prepare
docker-compose build

# Start
docker-compose up -d

# Follow logs
docker-compose logs -f anchor-server

# Check status
docker-compose ps

# Direct Docker (if not using compose)
docker build -t anchor-server .
docker run -d --name anchor-server \
  -p 8000:8000 \
  -p 172.16.1.241:5555:5555/udp \
  -v $(pwd)/data:/data \
  -v $(pwd)/anchors.yml:/app/anchors.yml:ro \
  anchor-server
```

## API Endpoints

- `GET /api/anchors` — List all anchors with current tag counts
- `GET /api/tags` — List all tags with current locations (latest 1000)
- `GET /api/tags/{tag_id}` — Get details for a single tag
- `GET /api/sightings?limit=100` — Recent sightings/movements
- `POST /api/clear` — Clear all tags and sightings

## Architecture

- **UDP Listener** (port 5555): Receives tag reports from anchors
- **Parser**: Extracts tag IDs from payloads (hex or ASCII patterns)
- **SQLite DB**: Stores tags, sightings, and location history
- **Web UI**: Real-time dashboard polling API every 2 seconds
- **Static Files**: Served from `static/index.html`

## File Structure

```
anchor-tracker/
├── Dockerfile          # Python 3.11 + FastAPI
├── docker-compose.yml  # Service definition
├── requirements.txt    # Python dependencies
├── main.py             # FastAPI app + UDP listener
├── anchors.yml         # Anchor IP-to-label mapping
├── static/
│   └── index.html      # Web dashboard
├── tera_term_commands.txt
├── README.md
└── data/               # SQLite DB (created at runtime)
```

## Firewall / Network

- Allow **UDP 5555** from anchor network range (e.g., 172.16.1.0/20)
- Allow **TCP 8000** for web dashboard access
- If Docker host is not the gateway, anchors still communicate on same L2 segment

## Troubleshooting

- **No tags appearing**: Check anchors are actually sending to port 5555 (use tcpdump)
- **Dashboard shows wrong IP**: Update `anchors.yml` and restart container
- **Port 5555 in use**: Change port in `docker-compose.yml` and anchors config
- **Database locked**: Ensure only one container is running at a time

## Notes

- Default host is `172.16.1.241`. If deploying elsewhere, update:
  - `docker-compose.yml` port binding
  - `anchors.yml` server destination
  - Tera Term commands for anchors
- Use `docker-compose logs anchor-server` to debug parsing or connection issues
