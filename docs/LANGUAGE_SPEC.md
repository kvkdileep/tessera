# Tessera Language Specification (v0.1 Draft)

## Design Goals
1. **Zero ambient hardware authority**: Hardware registers, IRQs, and DMA regions are passed explicitly as `cap<Resource>` tokens and declared in `cap_decl` manifests.
2. **Compile-time effect & timing lattice**: Functions declare `effect(...)` constraints (`irq_safe`, `no_alloc`, `no_panic`, `allocates`, `can_panic`, `wcet <= N`). Callers cannot silently violate callee effects or real-time cycle budgets.
3. **Explicit TCB boundaries (`trusted_hw`)**: Raw hardware or privileged assembly operations live inside `trusted_hw @invariant(...) { ... }` blocks and are counted in every build's TCB audit.
4. **Canonical agent-friendly syntax**: No textual preprocessor macros, one deterministic formatting style (`tess fmt`), and machine-applicable `fixit` JSON diagnostics (`tess check --diag=json`).

## Example
```text
module timer_clint
profiles [bare, rtos, mobile, laptop]

cap_decl timer_mmio: MMIO(clint0)

fn handle_timer_irq(clint: cap<MMIO(clint0)>, ticks: u64) -> u64 effect(irq_safe, no_alloc, no_panic, wcet <= 200) {
    let status: u32 = clint.read_reg(0x00)
    if status != 0 {
        return ticks + 1
    }
    return ticks
}
```
