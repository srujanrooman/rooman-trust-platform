## Summary
<!-- What and why. Link the SDD spec / requirement (RT-xxx / FR-xxx) and any ADR. -->

## Spec traceability
- Spec / requirement:
- ADR(s):
- Spec updated in the SDD package first? [ ] yes [ ] not needed

## Checklist
- [ ] Conventional commit title (`feat(vendors): ...`)
- [ ] Tests added/updated (unit / integration / security as relevant)
- [ ] Tenant-aware: new tenant tables have `tenant_id`, RLS, and a cross-tenant negative test
- [ ] No secrets, real customer data, or production endpoints committed
- [ ] AI changes go through the AI gateway; no direct provider calls; consequential actions stay human-approved
- [ ] Migration reviewed (expand/contract, RLS + grants in same migration)
- [ ] Docs updated
- [ ] CI green

## Risk and rollback
