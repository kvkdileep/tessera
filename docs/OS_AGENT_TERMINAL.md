# TesseraOS Agent Terminal & Authenticated A2A Gateway

Instead of shipping a heavy desktop environment or graphical shell on laptops and servers, **TesseraOS** boots directly into a minimalist, **Google-search-style OS Agent Terminal** paired with an authenticated **Agent-to-OS-Agent (A2A) JSON gateway**.

## 1. Boot-Time Search Terminal (Humans)
Upon boot (`python3 tessera_cli.py boot images/laptop_os.image.json`), the system renders one crisp prompt:

```text
==========================================================================
  TesseraOS Agent Terminal | image=workstation-laptop | profile=laptop | arch=riscv64
  peer=local-operator | caps=*
==========================================================================
[ Search / Ask Tessera Agent > ]
```

Type tasks naturally:
- `check system health`
- `list all drivers and irq allocations`
- `build and verify rtos on esp32`
- `inspect nvme storage`
- `lockdown network`
- `set power save mode`

## 2. Authenticated External Agent Gateway (A2A)
External agents never get ambient root access. They must authenticate using a signed capability token (`tess1.<peer>|<caps>|<exp>.<hmac>`):

```bash
# Mint a least-privilege token for an external monitoring agent
TOKEN=$(python3 tessera_cli.py agent-token --peer monitor-bot --caps sys.inspect,drv.list,net.status)

# Start the OS Agent gateway
python3 tessera_cli.py agent-serve images/server_os.image.json --port 7355
```

- `POST /v1/agent/auth` — verifies the capability token.
- `POST /v1/agent/job` (`Authorization: Bearer <TOKEN>`) — routes natural-language tasks, enforces `session.has_caps(req_caps)`, executes the job, and returns a structured `JobReceipt`.
- `GET /v1/agent/jobs` — returns the audited job log.
