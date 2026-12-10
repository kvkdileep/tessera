# Tessera Agent Manager & Secure OS API Plugin Bus

In **TesseraOS**, the package manager operates as an **Agent Manager (`tessera_cli.py agent`)** so you can install capability-scoped agents/plugins and expose secure OS APIs for them to connect and operate safely:

## CLI Usage
```bash
# Search available signed agents & plugins
python3 tessera_cli.py agent search

# Install an agent (verifies signature, resolves dependencies, mints scoped token)
python3 tessera_cli.py agent install bbmc-agent

# List installed agents, granted capabilities, exposed APIs, and generations
python3 tessera_cli.py agent list

# Remove an agent or rollback to a previous generation (revokes issued tokens immediately)
python3 tessera_cli.py agent remove bbmc-agent
python3 tessera_cli.py agent rollback 1
```

## Secure OS Connection APIs (`os_agent/server.py`)
- `POST /v1/agents/connect` (`Authorization: Bearer <agent_token>`) — authenticated handshake returning granted capabilities and OS API endpoints.
- `GET /v1/agents/installed` — inspects installed agents and their registered APIs.
- `POST /v1/agent/job` — executes capability-checked OS tasks.
- `POST /v1/agent/attenuate` & `POST /v1/agent/revoke` — delegates narrower sub-agent tokens or revokes access instantaneously.
