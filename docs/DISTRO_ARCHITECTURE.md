# TesseraOS Distribution Architecture (v1.0.0)

TesseraOS now brings together all five layers of a modern Linux-grade distribution while preserving zero-ambient-authority capability security:

1. **Kernel & Drivers (`kernel/`, `drivers/`, `net/`, `ocp/`):** Multi-profile (`bare`, `rtos`, `mobile`, `laptop`, `server`) with SMP per-CPU queues, slab/region pools, capability VFS, zero-alloc networking, and OCP BBMC/FPGA/SPDM/RAS protocols.
2. **Init & Service Supervisor (`init/`, `services/`):** Topological `after` dependency graph, crash recovery restarts, and per-service capability enforcement (`tessera_cli.py service boot`).
3. **POSIX/Linux ABI & Userland (`compat/linux_abi.tes`, `userland/coreutils.py`):** Capability-translated syscall dispatcher (`SYS_read`, `SYS_write`, `SYS_getpid`, `SYS_socket`) and built-in coreutils (`uname`, `ls`, `cat`, `df`, `ps`, `dmesg`, `ip`, `service`) inside the boot OS Agent terminal.
4. **Signed Package Manager (`pkg/repo.json`, `tesserakit/pkg_mgr.py`):** HMAC/SHA-256 verified installs, recursive dependency solver, capability escalation audit, and NixOS-style atomic generation rollbacks (`tessera_cli.py pkg`).
5. **A/B OTA RootFS & Readiness Loop (`tesserakit/distro.py`, `tesserakit/distro_loop.py`):** Produces bootable `.img`/`.img.xz`, `sbom.json`, `TESSERA.CAP`, and A/B OTA failover slots (`tessera_cli.py distro-build`, `tessera_cli.py distro-loop`).
